from hashlib import sha256
from typing import override

from pydantic import TypeAdapter
from sqlalchemy import select

from framework.common.contracts import SnowflakeId
from framework.common.dates.date_utils import DateUtils
from framework.common.exception import ServiceException
from framework.starter_ai.public import (
    Claim,
    Limits,
    ModuleCount,
    NormalizedCall,
    PreparedCall,
    PreviewSnapshot,
    SearchResult,
    ToolCall,
    ToolResult,
    ToolSpec,
)
from framework.starter_database.public import SessionProvider
from framework.starter_di.public import Inject, service
from framework.starter_i18n.public import I18nTranslator
from framework.starter_security.public import (
    LogRecordContext,
    LogRecordSpec,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
    SecurityService,
    SecuritySettings,
    log_record,
)
from framework.starter_web.public import RequestContext, RoutePolicy
from module_ai.controller.admin.tool.vo.catalog_resp_vo import CatalogRespVO
from module_ai.controller.admin.tool.vo.grant_req_vo import GrantReqVO
from module_ai.controller.admin.tool.vo.policy_update_req_vo import PolicyUpdateReqVO
from module_ai.controller.admin.tool.vo.route_resp_vo import RouteRespVO
from module_ai.dal.dataobject.action.ai_action_do import AiActionDO
from module_ai.dal.dataobject.tool.ai_tool_policy_do import AiToolPolicyDO
from module_ai.dal.mapper.action.ai_action_mapper import AiActionMapper
from module_ai.dal.mapper.tool.ai_tool_policy_mapper import AiToolPolicyMapper
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.definitions.enums.ai_action_state_enum import AiActionStateEnum
from module_ai.framework.tool.catalog_resource import CatalogResource
from module_ai.framework.tool.route_catalog import RouteCatalog
from module_ai.framework.tool.route_invoker import RouteInvoker
from module_ai.service.chat.chat_service import ChatService
from module_ai.service.model.model_service import ModelService
from module_ai.service.tool.tool_service import ToolService
from module_ai.util.tool.argument_utils import ArgumentUtils


@service(interface=ToolService)
class ToolServiceImpl(ToolService):
    database: SessionProvider = Inject()
    dates: DateUtils = Inject()
    chat: ChatService = Inject()
    policies: AiToolPolicyMapper = Inject()
    actions: AiActionMapper = Inject()
    resource: CatalogResource = Inject()
    translator: I18nTranslator = Inject()
    invoker: RouteInvoker = Inject()
    models: ModelService = Inject()
    security: SecurityService = Inject()
    security_settings: SecuritySettings = Inject()
    log_context: LogRecordContext = Inject()
    _snapshot: RouteCatalog | None = None
    _grants = TypeAdapter(list[GrantReqVO])
    _confirm = RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permissions=("ai:chat:confirm",)
    )

    def _catalog(self) -> RouteCatalog:
        self.invoker.employee()
        app = RequestContext.current().connection.app
        if not app.state.web_routes.published:
            raise ServiceException(Errors.UNSUPPORTED_ROUTE)
        if self._snapshot is None or self._snapshot.routes is not app.router.routes:
            self._snapshot = RouteCatalog(
                app.router.routes, self.resource.load(), self.translator.catalog
            )
        return self._snapshot

    @override
    async def catalog(self) -> CatalogRespVO:
        catalog = self._catalog()
        row = await self.policies.select_admin()
        limits = await self.models.load_limits()
        # 失效项保留在完整授权里供管理员显式移除，执行时另按定义摘要筛选。
        return CatalogRespVO(
            version=row.version,
            catalog_hash=catalog.catalog_hash,
            mode=limits.mode,
            routes=tuple(catalog.details.values()),
            grants=self._grants.validate_json(row.grants_json),
        )

    @staticmethod
    def _valid_fields(grant: GrantReqVO, detail: RouteRespVO) -> bool:
        fields = set(grant.result_fields)
        return len(fields) == len(grant.result_fields) and fields.issubset(detail.selectable_fields)

    @staticmethod
    def _policy_changes(
        routes: dict[str, RouteRespVO], previous: list[GrantReqVO], current: list[GrantReqVO]
    ) -> str:
        old = {g.route_key: g for g in previous}
        new = {g.route_key: g for g in current}
        added = [key for key in new if key not in old]
        removed = [key for key in old if key not in new]
        common = old.keys() & new.keys()
        fields = sum(set(old[k].result_fields) != set(new[k].result_fields) for k in common)
        definitions = sum(old[k].definition_hash != new[k].definition_hash for k in common)
        writes = sum(routes[k].effect == "write" for k in new)

        def names(keys: list[str]) -> str:
            # 已下线的接口在旧策略中只剩标识，仍需如实记下取消了哪项授权。
            labels = [routes[k].summary if k in routes else k for k in keys[:20]]
            return "、".join(labels) + (f"等 {len(keys)} 个" if len(keys) > 20 else "")

        parts = [f"共开放 {len(new)} 个接口，其中写接口 {writes} 个"]
        if added:
            parts.append(f"新增 {names(added)}")
        if removed:
            parts.append(f"取消 {names(removed)}")
        if definitions:
            parts.append(f"接口定义更新 {definitions} 个")
        parts.append(f"返回字段调整 {fields} 个")
        if not (added or removed or fields or definitions):
            parts.append("授权没有变化")
        return "。".join(parts)

    @override
    @log_record(
        LogRecordSpec(
            type="AI 接口授权",
            sub_type="保存",
            success="{{ changes }}",
            biz_no="{{ policy_id }}",
            capture=(),
        )
    )
    async def update(self, req: PolicyUpdateReqVO) -> None:
        catalog = self._catalog()
        if req.catalog_hash != catalog.catalog_hash:
            raise ServiceException(Errors.CATALOG_CHANGED)
        required = set()
        seen = set()
        for grant in req.grants:
            key = grant.route_key
            if key in seen:
                ArgumentUtils.invalid("grants", "invalid_value")
            seen.add(key)
            detail = catalog.details.get(key)
            if detail is None or grant.definition_hash != detail.definition_hash:
                raise ServiceException(Errors.CATALOG_CHANGED)
            if detail.advice == "locked":
                raise ServiceException(Errors.TOOL_LOCKED)
            if not self._valid_fields(grant, detail):
                ArgumentUtils.invalid("grants", "invalid_choice")
            if detail.advice == "not_recommended":
                required.add(key)
        if required != set(req.acknowledged) or len(required) != len(req.acknowledged):
            raise ServiceException(Errors.ACK_REQUIRED)
        if req.version == 2147483647:
            raise ServiceException(Errors.VERSION_CONFLICT)
        grants = self._grants.dump_json(req.grants, by_alias=True).decode()
        async with self.database.transaction():
            if self.security_settings.bizlog_enabled:
                row = await self.policies.select_admin()
                previous = self._grants.validate_json(row.grants_json)
                self.log_context.put("policy_id", row.id)
                self.log_context.put(
                    "changes", self._policy_changes(catalog.details, previous, req.grants)
                )
            changed = await self.policies.update_by_condition(
                {"version": req.version + 1, "grants_json": grants},
                AiToolPolicyDO.scope_code == "admin",
                AiToolPolicyDO.version == req.version,
            )
            if changed != 1:
                raise ServiceException(Errors.VERSION_CONFLICT)

    async def _available(
        self, catalog: RouteCatalog, spec: ToolSpec | None = None
    ) -> tuple[Limits, int, dict[str, GrantReqVO]]:
        limits = await self.models.load_limits()
        if not limits.enabled:
            raise ServiceException(Errors.AI_DISABLED)
        row = await self.policies.select_admin()
        grants = self._grants.validate_json(row.grants_json)
        if spec is not None:
            detail = catalog.details.get(spec.route_key)
            if detail is None or spec.definition_hash != detail.definition_hash:
                raise ServiceException(Errors.CATALOG_CHANGED)
            if detail.advice == "locked":
                raise ServiceException(Errors.TOOL_LOCKED)
            if spec != catalog.spec(detail):
                raise ServiceException(Errors.ACTION_MISMATCH)
            if detail.effect == "write" and limits.mode != "read_write":
                raise ServiceException(Errors.READ_ONLY)
        candidates = {}
        for grant in grants:
            key = grant.route_key
            if spec is not None and key != spec.route_key:
                continue
            detail = catalog.details.get(key)
            if (
                detail is None
                or detail.advice == "locked"
                or grant.definition_hash != detail.definition_hash
            ):
                continue
            if detail.effect == "write" and limits.mode != "read_write":
                continue
            if not self._valid_fields(grant, detail) or key in candidates:
                raise ServiceException(Errors.CONFIG_INVALID)
            candidates[key] = grant
        if spec is not None and not candidates:
            raise ServiceException(Errors.TOOL_DISABLED)
        protected = {
            key: catalog.policies[key]
            for key in candidates
            if catalog.policies[key].requires_identity
        }
        protected["confirm"] = self._confirm
        allowed = await self.security.allowed_policies(protected)
        effective = {
            key: grant
            for key, grant in candidates.items()
            if (key not in protected or key in allowed)
            and (catalog.details[key].effect == "read" or "confirm" in allowed)
        }
        if spec is not None and not effective:
            raise SecurityException(SecurityErrorCodes.DENIED)
        return limits, row.version, effective

    @override
    async def module_counts(self) -> tuple[ModuleCount, ...]:
        catalog = self._catalog()
        _, _, grants = await self._available(catalog)
        return catalog.modules([catalog.details[key] for key in grants])

    @override
    async def open_summaries(self, route_keys: tuple[str, ...]) -> tuple[str, ...]:
        catalog = self._catalog()
        _, _, grants = await self._available(catalog)
        return tuple(
            catalog.spec(catalog.details[key]).summary for key in route_keys if key in grants
        )

    @override
    async def search(self, query: str, turn_limits: Limits) -> SearchResult:
        catalog = self._catalog()
        limits, _, grants = await self._available(catalog)
        # 即使管理员刚切回读写，本轮只读限制仍适用于未列出的名称。
        routes = [
            catalog.details[key]
            for key in grants
            if turn_limits.mode == "read_write" or catalog.details[key].effect == "read"
        ]
        return catalog.search(routes, query, min(turn_limits.tool_limit, limits.tool_limit))

    @override
    async def prepare(self, spec: ToolSpec, call: ToolCall) -> PreparedCall:
        catalog = self._catalog()
        _, version, _ = await self._available(catalog, spec)
        validator = catalog.arguments[spec.route_key]
        normalized = validator.normalize(
            spec, validator.prepare_arguments(spec, call.arguments, self.dates)
        )
        return PreparedCall(
            spec=spec,
            normalized=normalized,
            argument_hash=ArgumentUtils.digest(normalized.model_dump(by_alias=True)),
            policy_version=version,
            snapshot=PreviewSnapshot(
                names=(),
                related={},
                removed={},
                current={},
                current_names={},
                unread=(),
                unchanged=(),
            ),
        )

    async def _check(
        self, catalog: RouteCatalog, call: PreparedCall
    ) -> tuple[Limits, GrantReqVO, NormalizedCall]:
        spec = call.spec
        limits, version, grants = await self._available(catalog, spec)
        if version != call.policy_version:
            raise ServiceException(Errors.CATALOG_CHANGED)
        validator = catalog.arguments[spec.route_key]
        values = call.normalized.model_dump()
        args = {key: values[key] for key in validator.schema["properties"]}
        normalized = validator.normalize(spec, args)
        # Python 会把 0 与 False 判为相等，须比较规范 JSON，派发也只用重新校验的副本。
        if (
            ArgumentUtils.encode(normalized.model_dump(by_alias=True))
            != ArgumentUtils.encode(call.normalized.model_dump(by_alias=True))
            or ArgumentUtils.digest(normalized.model_dump(by_alias=True)) != call.argument_hash
        ):
            raise ServiceException(Errors.ACTION_MISMATCH)
        return limits, grants[spec.route_key], normalized

    @override
    async def revalidate(self, call: PreparedCall) -> None:
        await self._check(self._catalog(), call)

    @override
    async def execute_read(self, call: PreparedCall) -> ToolResult:
        if call.spec.effect != "read":
            raise ServiceException(Errors.READ_ONLY)
        return await self._execute(call, None)

    @override
    @log_record(
        LogRecordSpec(
            type="AI 操作",
            sub_type="本人确认",
            biz_no="{{ action_id }}",
            success="已执行 {{ route }}",
            fail="未获得成功回执，请核对操作记录",
        )
    )
    async def execute_claimed(self, claim: Claim, call: PreparedCall) -> ToolResult:
        if (
            not isinstance(claim, Claim)
            or type(claim.action_id) is not int
            or claim.action_id <= 0
            or call.spec.effect != "write"
        ):
            raise ServiceException(Errors.ACTION_MISMATCH)
        if self.security_settings.bizlog_enabled:
            self.log_context.put("action_id", claim.action_id)
            self.log_context.put("route", call.spec.route_key)
        return await self._execute(call, claim)

    async def _execute(self, call: PreparedCall, claim: Claim | None) -> ToolResult:
        catalog = self._catalog()
        limits, grant, normalized = await self._check(catalog, call)
        if claim is not None:
            await self._check_claim(claim, call)
        key = call.spec.route_key
        return await self.invoker.invoke(
            catalog.endpoints[key],
            catalog.details[key],
            normalized,
            grant.result_fields,
            limits.result_bytes,
            catalog.unknown_codes[key],
        )

    async def _check_claim(self, claim: Claim, call: PreparedCall) -> None:
        """占用和单次消费归确认服务。派发前只核验本次已提交的占用，不能用 ID 恢复资格。"""
        employee = self.invoker.employee()
        action = AiActionDO
        async with self.database.read_session(force_primary=True) as session:
            now = self.chat.clock(session.sync_session.dialect_name)
        found = await self.actions.read_from_primary(
            select(action.id).where(
                action.id == claim.action_id,
                action.user_id == SnowflakeId.parse_input(employee.account_id),
                action.family_hash == sha256(employee.family_id.encode()).hexdigest(),
                action.state == AiActionStateEnum.EXECUTING.code,
                action.decision == "approve",
                action.execute_until > now,
                action.route_key == call.spec.route_key,
                action.definition_hash == call.spec.definition_hash,
                action.policy_version == call.policy_version,
                action.argument_hash == call.argument_hash,
            )
        )
        if found.scalar_one_or_none() is None:
            raise ServiceException(Errors.ACTION_MISMATCH)

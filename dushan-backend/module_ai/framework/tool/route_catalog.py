import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict

from fastapi.routing import APIRoute

from framework.common.exception import ServiceException
from framework.starter_ai.public import ModuleCount, SearchResult, ToolSpec
from framework.starter_web.public import Result, RoutePolicy
from framework.starter_web.routing.published_routes import PublishedRoutes
from module_ai.controller.admin.tool.vo.route_resp_vo import RouteRespVO
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.framework.tool.catalog_entry import CatalogEntry
from module_ai.framework.tool.field_values import FieldValues
from module_ai.util.tool.argument_utils import ArgumentUtils
from module_ai.util.tool.result_utils import ResultUtils


class RouteCatalog:
    """只持有同一次发布的静态定义。接口语义变更而结构未变时也要更新版本。"""

    SEMANTIC_VERSION = 2
    MODULE_NAMES = {
        "system": "员工与系统管理",
        "infra": "基础设施",
        "member": "会员",
        "product": "商品",
        "pay": "支付",
        "trade": "商城交易",
        "crm": "客户管理",
        "bpm": "审批流程",
        "im": "即时通讯",
        "ai": "AI 助手",
    }

    def __init__(self, routes: PublishedRoutes, entries: Mapping[str, CatalogEntry], i18n):
        if not isinstance(routes, PublishedRoutes):
            raise ServiceException(Errors.UNSUPPORTED_ROUTE)
        self.routes = routes
        self.i18n = i18n
        self._labels = {}
        self.endpoints: dict[str, APIRoute] = {}
        self.policies: dict[str, RoutePolicy] = {}
        self.details: dict[str, RouteRespVO] = {}
        self.arguments: dict[str, ArgumentUtils] = {}
        self.unknown_codes: dict[str, tuple[int, ...]] = {}
        for route in routes:
            if not isinstance(route, APIRoute) or not route.path.startswith("/admin-api/"):
                continue
            # 支付平台回调使用独立回执协议，不属于员工接口。
            if route.path.startswith("/admin-api/pay/notify/"):
                continue
            for method in sorted(route.methods):
                key = f"{method} {route.path}"
                if key in self.endpoints:
                    raise ValueError(f"重复的员工接口 {key}")
                policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
                if not isinstance(policy, RoutePolicy):
                    raise ValueError(f"员工接口缺少访问策略 {key}")
                self.endpoints[key] = route
                self.policies[key] = policy
                self.details[key] = self._describe(key, method, route, policy, entries.get(key))
                detail = self.details[key]
                if detail.parameter_schema is not None:
                    self.spec(detail)
                for group in set(detail.value_keys.values()):
                    self._enum_labels(group)
        self.catalog_hash = ArgumentUtils.digest(
            {k: v.definition_hash for k, v in self.details.items()}
        )

    @staticmethod
    def _unassessed(method: str, path: str, locked: bool) -> CatalogEntry:
        return CatalogEntry(
            method=method,
            path=path,
            name_en=None,
            effect="write",
            advice="locked" if locked else "not_recommended",
            reason_zh="未评估，涉及身份、配置或不支持的请求响应格式。"
            if locked
            else "未评估，请核对用途、权限和返回字段。",
            reason_en="Unreviewed. Identity, configuration or unsupported format."
            if locked
            else "Unreviewed. Check purpose, access and output fields.",
            sensitive_fields=[],
            free_text_fields=[],
        )

    def _describe(
        self,
        key: str,
        method: str,
        route: APIRoute,
        policy: RoutePolicy,
        entry: CatalogEntry | None,
    ) -> RouteRespVO:
        evaluated = entry is not None
        path = route.path
        module = path.split("/")[2]
        if entry is None:
            protected = (
                module == "ai"
                or path.startswith(("/admin-api/system/auth/", "/admin-api/system/oauth2/open/"))
                or path.startswith("/admin-api/infra/config/")
                and method != "GET"
                or re.search(
                    r"(?:password|credential|secret|token|upload|download|login)", path, re.I
                )
                or not isinstance(route.response_model, type)
                or not issubclass(route.response_model, Result)
            )
            entry = self._unassessed(method, path, bool(protected))
        if module == "ai" and entry.advice != "locked":
            raise ValueError(f"AI 控制面必须锁定 {key}")
        schema = None
        output = {}
        leaves = {}
        if entry.advice != "locked":
            try:
                arguments = ArgumentUtils(route)
            except ServiceException as exc:
                if evaluated:
                    raise ValueError(f"请修正不支持的接口分级 {key}") from exc
                entry = self._unassessed(method, path, True)
            else:
                if entry.effect == "write":
                    entry.validate_references(arguments.parameter_names)
                schema = arguments.schema
                if route.response_model is not None:
                    if not issubclass(route.response_model, Result):
                        raise ValueError(f"缺少 Result 契约 {key}")
                    output = route.response_model.model_json_schema(
                        by_alias=route.response_model_by_alias, mode="serialization"
                    )
                if not evaluated and any(
                    re.fullmatch(
                        r"(?:password|access_?token|refresh_?token|api_?key|client_?secret|private_?key)",
                        name,
                        re.I,
                    )
                    for model in (
                        schema,
                        output,
                        *arguments.definitions.values(),
                        *output.get("$defs", {}).values(),
                    )
                    for name in model.get("properties", {})
                ):
                    entry = self._unassessed(method, path, True)
                    schema = None
                else:
                    self.arguments[key] = arguments
                    leaves = ResultUtils.fields(route, output, entry.sensitive_fields)
        fields = tuple(leaves)
        self.unknown_codes[key] = entry.unknown_codes
        summary = route.name if route.summary is None else route.summary
        tags = tuple(dict.fromkeys(route.tags))
        definition = ArgumentUtils.digest(
            {
                "version": self.SEMANTIC_VERSION,
                "key": key,
                "endpoint": f"{route.endpoint.__module__}.{route.endpoint.__qualname__}",
                "summary": summary,
                "description": route.description,
                "tags": tags,
                "policy": {
                    **asdict(policy),
                    "realm": None if policy.realm is None else policy.realm.value,
                },
                "input": schema,
                "validation": self.arguments[key].input_hash if key in self.arguments else None,
                "byAlias": route.response_model_by_alias,
                "excludeNone": route.response_model_exclude_none,
                "excludeDefaults": route.response_model_exclude_defaults,
                "excludeUnset": route.response_model_exclude_unset,
                "output": output,
                "fields": fields,
                "entry": entry.model_dump(mode="json", exclude_none=True, exclude={"name_en"}),
                "evaluated": evaluated,
            }
        )
        return RouteRespVO(
            route_key=key,
            definition_hash=definition,
            module=module,
            method=method,
            path=path,
            summary=summary,
            name_en=entry.name_en,
            tags=tags,
            evaluated=evaluated,
            permissions=policy.permissions,
            roles=policy.roles,
            scopes=policy.scopes,
            permission_mode=policy.permission_mode,
            role_mode=policy.role_mode,
            scope_mode=policy.scope_mode,
            requires_identity=policy.requires_identity,
            realm=None if policy.realm is None else policy.realm.value,
            domain=policy.domain,
            effect=entry.effect,
            advice=entry.advice,
            reason_zh=entry.reason_zh,
            reason_en=entry.reason_en,
            selectable_fields=fields,
            exclude_none=route.response_model_exclude_none,
            datetime_fields=frozenset(
                path for path, node in leaves.items() if node.get("format") == "date-time"
            ),
            value_keys={
                path: label_key
                for path, node in leaves.items()
                if node.get("type") == "integer"
                and (label_key := FieldValues.value_key(node["description"])) is not None
            },
            initial_fields=fields,
            parameter_schema=schema,
            sensitive_fields=entry.sensitive_fields,
            free_text_fields=entry.free_text_fields,
        )

    def _enum_labels(self, key: str) -> dict[str, str]:
        if key not in self._labels:
            prefix = key + "."
            labels = {
                name.removeprefix(prefix): text
                for bundle in self.i18n.bundles["zh-CN"].values()
                for name, text in bundle.items()
                if name.startswith(prefix)
            }
            if not labels:
                raise ValueError(f"枚举缺少中文名称 {key}")
            self._labels[key] = labels
        return self._labels[key]

    def spec(self, detail: RouteRespVO) -> ToolSpec:
        if detail.parameter_schema is None:
            raise ServiceException(Errors.TOOL_LOCKED)
        spec = ToolSpec(
            route_key=detail.route_key,
            definition_hash=detail.definition_hash,
            effect=detail.effect,
            summary=detail.summary,
            input_schema=detail.parameter_schema,
        )
        # 只裁剪模型看到的副本，原始定义仍用于摘要、VO 校验和执行。
        if spec.effect == "write" and "body" in spec.input_schema["properties"]:
            for body in ArgumentUtils.body_variants(spec.input_schema):
                generated = ArgumentUtils.generated_fields(body)
                for name in generated:
                    del body["properties"][name]
                if generated and "required" in body:
                    body["required"] = [name for name in body["required"] if name not in generated]
        nodes = [("", spec.input_schema)]
        while nodes:
            name, node = nodes.pop()
            if isinstance(node, list):
                nodes.extend(enumerate(node))
            elif isinstance(node, dict):
                nodes.extend(node.items())
                desc = node.get("description")
                key = FieldValues.value_key(desc) if isinstance(desc, str) else None
                if key is not None:
                    labels = self._enum_labels(key)
                    prop = ArgumentUtils.branch(node, None, spec.input_schema.get("$defs", {}))
                    prop = prop.get("items", prop)
                    allowed = [prop["const"]] if "const" in prop else prop.get("enum", labels)
                    codes = set(map(str, allowed))
                    pairs = [f"{v} {t}" for v, t in labels.items() if v in codes]
                    node["description"] += "。可选值：" + "，".join(pairs)
        return spec

    @classmethod
    def modules(cls, routes: list[RouteRespVO]) -> tuple[ModuleCount, ...]:
        counts = Counter(item.module for item in routes)
        return tuple(
            ModuleCount(module=name, name=cls.MODULE_NAMES.get(name, name), count=counts[name])
            for name in sorted(counts)
        )

    def search(self, routes: list[RouteRespVO], query: str, limit: int) -> SearchResult:
        query = query.strip()
        if not 1 <= len(query) <= 64 or limit < 1:
            ArgumentUtils.invalid("query", "invalid_value")
        query = query.casefold()
        terms = {
            term.removesuffix("s")
            if re.fullmatch(r"[a-z]{4,}s", term) and not term.endswith("ss")
            else term
            for term in query.split()
        }
        scores = []
        partial = []
        pairs = (
            [query[i : i + 2] for i in range(len(query) - 1)]
            if re.fullmatch(r"[\u3400-\u9fff]{3,}", query)
            else []
        )
        for row in routes:
            tags = {tag.casefold() for tag in row.tags}
            path = row.path.casefold()
            summary = row.summary.casefold()
            description = self.endpoints[row.route_key].description.casefold()
            name = self.MODULE_NAMES.get(row.module, row.module).casefold()
            action = path.rsplit("/", 1)[1]
            # 员工常用 details 和 list 称呼详情与列表，保留原路径用于精确匹配。
            label = {"get": "details", "page": "list"}.get(action, action)
            text = "\n".join(
                (summary, description, path, row.module, name, label, *tags, *row.permissions)
            ).casefold()
            if row.name_en is not None:
                text += "\n" + row.name_en.casefold()
            hits = sum(term in text for term in terms)
            if hits:
                exact = query in tags or query == path
                scores.append(
                    (
                        -hits,
                        -int(exact),
                        -int(query in text),
                        -sum(term in name for term in terms),
                        -sum(term in summary for term in terms),
                        -sum(term in description for term in terms),
                        -sum(term in path.split("/") for term in terms),
                        -int(row.advice == "recommended"),
                        label != "list",
                        row.route_key,
                    )
                )
            elif pairs:
                # 无空格问句仅在常规搜索无结果时用相邻双字召回。
                count = sum(pair in text for pair in pairs)
                if count:
                    partial.append((-count, label != "list", row.route_key))
        matches = sorted(scores if scores else partial)
        remaining = (self.details[item[-1]].summary for item in matches[limit:])
        return SearchResult(
            modules=self.modules(routes),
            specs=tuple(self.spec(self.details[item[-1]]) for item in matches[:limit]),
            more=tuple(dict.fromkeys(remaining))[:20],
            total=len(matches),
        )

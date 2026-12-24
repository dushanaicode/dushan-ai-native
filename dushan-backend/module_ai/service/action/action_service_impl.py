import asyncio
import base64
import secrets
from datetime import timedelta
from hashlib import sha256
from time import monotonic
from typing import override
from weakref import WeakKeyDictionary

from httpx import HTTPError
from sqlalchemy import select

from framework.common.exception import (
    BaseBusinessException,
    GlobalErrorCodeConstants,
    ServiceException,
)
from framework.common.utils import AsyncioUtils
from framework.starter_ai.public import (
    AiErrorCodes,
    AiSettings,
    Claim,
    Decision,
    Limits,
    PreparedCall,
    Proposal,
    ReadRecord,
    Receipt,
    Turn,
)
from framework.starter_database.public import DatabaseException, SessionProvider
from framework.starter_di.public import ComponentScopeEnum, Inject, service
from framework.starter_security.public import (
    SecurityContext,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
    SecurityService,
)
from framework.starter_web.public import RoutePolicy
from module_ai.controller.admin.chat.vo.action_resp_vo import ActionRespVO
from module_ai.controller.admin.chat.vo.turn_key_req_vo import TurnKeyReqVO
from module_ai.controller.admin.chat.vo.turn_resp_vo import TurnRespVO
from module_ai.dal.dataobject.action.ai_action_do import AiActionDO
from module_ai.dal.dataobject.chat.ai_conversation_do import AiConversationDO
from module_ai.dal.dataobject.chat.ai_message_do import AiMessageDO
from module_ai.dal.mapper.action.ai_action_mapper import AiActionMapper
from module_ai.dal.mapper.chat.ai_conversation_mapper import AiConversationMapper
from module_ai.dal.mapper.chat.ai_message_mapper import AiMessageMapper
from module_ai.dal.mapper.tool.ai_tool_policy_mapper import AiToolPolicyMapper
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.framework.chat.action_receipt_builder import ActionReceiptBuilder
from module_ai.service.action.action_service import ActionService
from module_ai.service.chat.chat_service import ChatService
from module_ai.service.model.model_service import ModelService
from module_ai.service.tool.tool_service import ToolService


@service(interface=ActionService, scope=ComponentScopeEnum.SINGLETON)
class ActionServiceImpl(ActionService):
    database: SessionProvider = Inject()
    settings: AiSettings = Inject()
    security: SecurityContext = Inject()
    permissions: SecurityService = Inject()
    conversations: AiConversationMapper = Inject()
    messages: AiMessageMapper = Inject()
    actions: AiActionMapper = Inject()
    policies: AiToolPolicyMapper = Inject()
    chat: ChatService = Inject()
    models: ModelService = Inject()
    tools: ToolService = Inject()
    receipts: ActionReceiptBuilder = Inject()

    def __init__(self) -> None:
        # 引擎在同一请求任务内立即消费。只保留资格和截止时间，不缓存命令或凭据。
        self._claims: WeakKeyDictionary[asyncio.Task, tuple[Claim, float]] = WeakKeyDictionary()

    def _family(self) -> str:
        return sha256(self.security.require().family_id.encode()).hexdigest()

    async def _authorize(self, call: PreparedCall) -> Limits:
        policy = RoutePolicy(
            realm=SecurityRealm.ACCOUNT,
            domain="admin",
            permission_mode="all",
            permissions=("ai:chat:query", "ai:chat:send", "ai:chat:confirm"),
        )
        if "confirm" not in await self.permissions.allowed_policies({"confirm": policy}):
            raise SecurityException(SecurityErrorCodes.DENIED)
        limits = await self.models.load_limits()
        if not limits.enabled:
            raise ServiceException(Errors.AI_DISABLED)
        if limits.mode != "read_write":
            raise ServiceException(Errors.READ_ONLY)
        if (await self.policies.select_admin()).version != call.policy_version:
            raise ServiceException(Errors.CATALOG_CHANGED)
        await self.tools.revalidate(call)
        return limits

    @override
    async def save(self, turn: Turn, call: PreparedCall, reads: tuple[ReadRecord, ...]) -> Proposal:
        """提案和 waiting 必须一起生效，避免看见尚未提交的确认卡片。"""
        self.receipts.verify(call)
        sources = self.receipts.unread_target(call, reads)
        if sources:
            summaries = await self.tools.open_summaries(sources)
            if summaries:
                raise ServiceException(AiErrorCodes.UNREAD_TARGET, "、".join(summaries[:3]))
        call = self.receipts.with_snapshot(call, reads)
        if self.receipts.unchanged_update(call):
            raise ServiceException(AiErrorCodes.NO_CHANGES)
        clears, lists = self.receipts.unread_overwrites(call)
        if clears:
            raise ServiceException(AiErrorCodes.UNREAD_CLEAR, clears)
        if lists:
            raise ServiceException(AiErrorCodes.UNREAD_LIST, lists)
        missing = self.receipts.unverified_fields(turn, call, reads)
        if missing:
            raise ServiceException(AiErrorCodes.UNVERIFIED_VALUE, missing)
        kid = self.settings.active_kid
        if kid is None:
            raise ServiceException(Errors.CREDENTIAL_UNAVAILABLE)
        async with self.database.transaction():
            owner = self.chat.employee()
            conv = await self.conversations.select_owned_for_update(turn.conversation_id, owner)
            if conv is None:
                raise ServiceException(Errors.CONVERSATION_NOT_EXISTS)
            await self.chat.check_running(turn)
            limits = await self._authorize(call)
            now = await self.chat.now()
            row = AiActionDO(
                id=self.database.next_id(),
                message_id=turn.message_id,
                user_id=owner,
                family_hash=self._family(),
                route_key=call.spec.route_key,
                definition_hash=call.spec.definition_hash,
                policy_version=call.policy_version,
                argument_hash=call.argument_hash,
                args_kid=kid,
                state="pending",
                expires_at=now + timedelta(seconds=limits.confirm_seconds),
            )
            cipher, aad = self.receipts.cipher(row)
            nonce = secrets.token_bytes(12)
            sealed = cipher.encrypt(nonce, call.model_dump_json(by_alias=False).encode(), aad)
            row.args_cipher = base64.b64encode(nonce + sealed).decode("ascii")
            await self.actions.insert(row)
            await self._update_message(row, "running", "waiting", None)
            return self.receipts.proposal(row, call)

    async def _update_message(
        self, row: AiActionDO, expected: str, state: str, code: int | None
    ) -> None:
        msg = AiMessageDO
        count = await self.messages.update_by_condition(
            {"state": state, "error_code": code},
            msg.id == row.message_id,
            msg.role == "assistant",
            msg.user_id == row.user_id,
            msg.state == expected,
        )
        if count != 1:
            raise ServiceException(Errors.TURN_NOT_EXISTS)

    async def _owned(self, identifier: int, owner: int) -> tuple[AiActionDO, int]:
        action, msg, conv = AiActionDO, AiMessageDO, AiConversationDO
        result = await self.actions.read_from_primary(
            select(action, conv.id)
            .join(msg, msg.id == action.message_id)
            .join(conv, conv.id == msg.conversation_id)
            .where(
                action.id == identifier,
                action.user_id == owner,
                msg.user_id == owner,
                msg.role == "assistant",
                conv.user_id == owner,
            )
        )
        pair = result.one_or_none()
        if pair is None:
            raise ServiceException(Errors.ACTION_NOT_EXISTS)
        return pair[0], pair[1]

    @override
    async def read(self, identifier: int) -> Receipt:
        row, _ = await self._owned(identifier, self.chat.employee())
        return self.receipts.receipt(row, self.receipts.decode(row), await self.chat.now())

    @override
    async def turn(self, req: TurnKeyReqVO) -> TurnRespVO:
        async with self.database.transaction():
            now = await self.chat.now()
            reply, row = await self.chat.turn(req, now)
            action = None
            if row is not None:
                action = ActionRespVO.model_validate(
                    self.receipts.receipt(row, self.receipts.decode(row), now)
                )
            return TurnRespVO(
                conversation_id=reply.conversation_id,
                request_id=reply.request_id,
                state=reply.state,
                answer=reply.text,
                error_code=reply.error_code,
                error_text=reply.error_text,
                action=action,
            )

    async def _lock(self, identifier: int, conv_id: int, owner: int) -> AiActionDO:
        conv = await self.conversations.select_owned_for_update(conv_id, owner)
        if conv is None:
            raise ServiceException(Errors.ACTION_NOT_EXISTS)
        row = await self.actions.select_owned_for_update(identifier, owner)
        if row is None:
            raise ServiceException(Errors.ACTION_NOT_EXISTS)
        if row.family_hash != self._family():
            raise ServiceException(Errors.SESSION_CHANGED)
        return row

    @override
    async def claim(self, decision: Decision) -> Claim | Receipt:
        """先定位归属，再按对话、提案顺序加锁。只在独立事务明确提交后发放资格。"""
        owner = self.chat.employee()
        _, conv_id = await self._owned(decision.id, owner)
        async with self.database.transaction(propagation="requires_new") as session:
            row = await self._lock(decision.id, conv_id, owner)
            if row.argument_hash != decision.argument_hash:
                raise ServiceException(Errors.ACTION_MISMATCH)
            call = self.receipts.decode(row)
            receipt = self.receipts.receipt(row, call, await self.chat.now())
            if receipt.state == "expired":
                raise ServiceException(Errors.ACTION_EXPIRED)
            if receipt.state != "pending":
                if decision.decision != receipt.decision:
                    raise ServiceException(Errors.ACTION_DECIDED)
                return receipt
            approved = decision.decision == "approve"
            if approved:
                seconds = (await self._authorize(call)).tool_seconds
            now = await self.chat.now()
            values = {"decision": decision.decision, "decided_at": now}
            if approved:
                deadline = monotonic() + seconds
                values.update(state="executing", execute_until=now + timedelta(seconds=seconds))
            else:
                values.update(state="rejected", outcome="not_executed")
            action = AiActionDO
            changed = await self.actions.update_by_condition(
                values,
                action.id == decision.id,
                action.user_id == owner,
                action.family_hash == self._family(),
                action.state == "pending",
                action.argument_hash == decision.argument_hash,
                action.expires_at > self.chat.clock(session.sync_session.dialect_name),
            )
            if changed != 1:
                raise ServiceException(Errors.ACTION_EXPIRED)
            if not approved:
                await self._update_message(row, "waiting", "completed", None)
                return receipt.model_copy(
                    update={"decision": "reject", "state": "rejected", "outcome": "not_executed"}
                )
        claim = Claim(action_id=decision.id)
        self._claims[asyncio.current_task()] = (claim, deadline)
        return claim

    async def _record(self, row: AiActionDO, conv_id: int, receipt: Receipt) -> Receipt:
        """回执写入与消息终态同事务。失败时只能重查，绝不重新派发。"""
        try:
            async with self.database.transaction():
                current = await self._lock(row.id, conv_id, row.user_id)
                if current.state != "executing":
                    return self.receipts.receipt(
                        current, self.receipts.decode(current), await self.chat.now()
                    )
                action = AiActionDO
                changed = await self.actions.update_by_condition(
                    receipt.model_dump(
                        include={
                            "state",
                            "outcome",
                            "error_code",
                            "error_message",
                            "target_request_id",
                        }
                    ),
                    action.id == row.id,
                    action.user_id == row.user_id,
                    action.state == "executing",
                )
                if changed != 1:
                    raise ServiceException(Errors.ACTION_DECIDED)
                state = {
                    "succeeded": "completed",
                    "rolled_back": "failed",
                    "failed": "failed",
                    "not_executed": "failed",
                    "unknown": "unknown",
                }[receipt.state]
                await self._update_message(row, "waiting", state, receipt.error_code)
            return receipt
        except DatabaseException:
            return await self.read(row.id)

    def _result(
        self,
        receipt: Receipt,
        outcome: str,
        code: int | None,
        target: str | None = None,
        message: str | None = None,
    ) -> Receipt:
        state = "succeeded" if outcome == "committed" else outcome
        fields = receipt.model_dump(by_alias=False)
        fields.update(
            outcome=outcome,
            state=state,
            error_code=code,
            error_text=self.receipts.errors.resolve(code),
            error_message=message,
            note=self.receipts.note(receipt.route_key, state),
            target_request_id=target,
        )
        return Receipt.model_validate(fields)

    async def _execute(self, claim: Claim, call: PreparedCall, receipt: Receipt) -> Receipt:
        """进入原路由后，只有明确的提交证据可以改变未知结果。"""
        try:
            result = await self.tools.execute_claimed(claim, call)
        except DatabaseException as exc:
            if exc.outcome is not None and exc.outcome.value != "unknown":
                return self._result(receipt, exc.outcome.value, AiErrorCodes.TOOL_FAILED.code)
        except SecurityException as exc:
            return self._result(receipt, "not_executed", exc.error_code.code)
        except BaseBusinessException as exc:
            if exc.error_code in (
                GlobalErrorCodeConstants.VALIDATION_ERROR,
                Errors.CONFIG_INVALID,
                Errors.UNSUPPORTED_ROUTE,
                Errors.READ_ONLY,
                Errors.AI_DISABLED,
                Errors.CATALOG_CHANGED,
                Errors.TOOL_DISABLED,
                Errors.TOOL_LOCKED,
                Errors.ACTION_MISMATCH,
                Errors.SESSION_CHANGED,
            ):
                return self._result(receipt, "not_executed", exc.error_code.code)
            if "public_message" in exc.context:
                return self._result(
                    receipt,
                    "failed",
                    exc.error_code.code,
                    exc.context["target_request_id"],
                    exc.context["public_message"],
                )
            # 原接口可能在生成请求号前断开。只保存可核对的请求号，不保存异常正文。
            return self._result(
                receipt, "unknown", Errors.RESULT_UNKNOWN.code, exc.context.get("target_request_id")
            )
        else:
            return self._result(receipt, "committed", None, result.target_request_id)
        return self._result(receipt, "unknown", Errors.RESULT_UNKNOWN.code)

    async def _settle(self, row: AiActionDO, conv_id: int, receipt: Receipt) -> Receipt:
        async with asyncio.timeout(3), self.chat.step_scope():
            return await self._record(row, conv_id, receipt)

    @override
    async def dispatch_once(self, claim: Claim) -> Receipt:
        task = asyncio.current_task()
        if task not in self._claims or self._claims[task][0] is not claim:
            raise ServiceException(Errors.ACTION_DECIDED)
        _, deadline = self._claims.pop(task)
        row, conv_id = await self._owned(claim.action_id, self.chat.employee())
        if row.family_hash != self._family():
            raise ServiceException(Errors.SESSION_CHANGED)
        call = self.receipts.decode(row)
        receipt = self.receipts.receipt(row, call, await self.chat.now())
        if receipt.state != "executing":
            return receipt
        result = self._result(receipt, "not_executed", AiErrorCodes.TIMEOUT.code)
        try:
            async with asyncio.timeout(deadline - monotonic()):
                await self._authorize(call)
                if monotonic() < deadline and await self.chat.now() < row.execute_until:
                    result = self._result(receipt, "unknown", Errors.RESULT_UNKNOWN.code)
                    result = await self._execute(claim, call, receipt)
        except BaseBusinessException as exc:
            result = self._result(receipt, "not_executed", exc.error_code.code)
        except (OSError, HTTPError, RuntimeError) as exc:
            # 进入 execute_claimed 前超时为未执行；之后失联必须保留 unknown。
            if result.state == "not_executed":
                code = (
                    AiErrorCodes.TIMEOUT
                    if isinstance(exc, TimeoutError)
                    else AiErrorCodes.TOOL_FAILED
                )
                result = self._result(receipt, "not_executed", code.code)
        finally:
            saved = await AsyncioUtils.run_cancellation_shielded(self._settle(row, conv_id, result))
        return saved

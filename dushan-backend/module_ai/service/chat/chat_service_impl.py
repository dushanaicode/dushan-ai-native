import json
from contextlib import AbstractAsyncContextManager, nullcontext
from datetime import datetime, timedelta
from hashlib import sha256
from typing import override

from pydantic_core import PydanticCustomError
from sqlalchemy import ColumnElement, DateTime, func, select
from sqlalchemy.orm import aliased

from framework.common.contracts import SnowflakeId
from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.starter_ai.public import HistoryMessage, Limits, Turn
from framework.starter_data_permission.public import (
    DataPermissionErrorCodes,
    DataPermissionException,
    DataPermissionService,
)
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException, SessionProvider
from framework.starter_di.public import Inject, service
from framework.starter_security.public import SecurityContext, SecurityRealm, SecurityService
from framework.starter_web.public import RoutePolicy
from module_ai.controller.admin.chat.vo.chat_send_req_vo import ChatSendReqVO
from module_ai.controller.admin.chat.vo.conversation_create_req_vo import ConversationCreateReqVO
from module_ai.controller.admin.chat.vo.conversation_page_req_vo import ConversationPageReqVO
from module_ai.controller.admin.chat.vo.conversation_resp_vo import ConversationRespVO
from module_ai.controller.admin.chat.vo.history_query_req_vo import HistoryQueryReqVO
from module_ai.controller.admin.chat.vo.message_resp_vo import MessageRespVO, TurnState
from module_ai.controller.admin.chat.vo.model_option_resp_vo import ModelOptionRespVO
from module_ai.controller.admin.chat.vo.options_resp_vo import OptionsRespVO
from module_ai.controller.admin.chat.vo.turn_key_req_vo import TurnKeyReqVO
from module_ai.dal.dataobject.action.ai_action_do import AiActionDO
from module_ai.dal.dataobject.chat.ai_conversation_do import AiConversationDO
from module_ai.dal.dataobject.chat.ai_message_do import AiMessageDO
from module_ai.dal.dataobject.model.ai_model_do import AiModelDO
from module_ai.dal.dataobject.provider.ai_provider_do import AiProviderDO
from module_ai.dal.mapper.action.ai_action_mapper import AiActionMapper
from module_ai.dal.mapper.chat.ai_conversation_mapper import AiConversationMapper
from module_ai.dal.mapper.chat.ai_message_mapper import AiMessageMapper
from module_ai.dal.mapper.model.ai_model_mapper import AiModelMapper
from module_ai.dal.mapper.provider.ai_provider_mapper import AiProviderMapper
from module_ai.dal.mapper.tool.ai_tool_policy_mapper import AiToolPolicyMapper
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.framework.chat.action_receipt_builder import ActionReceiptBuilder
from module_ai.service.chat.chat_service import ChatService
from module_ai.service.model.model_service import ModelService


@service(interface=ChatService)
class ChatServiceImpl(ChatService):
    database: SessionProvider = Inject()
    security: SecurityContext = Inject()
    access: DataPermissionService = Inject()
    permissions: SecurityService = Inject()
    conversations: AiConversationMapper = Inject()
    message_mapper: AiMessageMapper = Inject()
    actions: AiActionMapper = Inject()
    receipts: ActionReceiptBuilder = Inject()
    models: AiModelMapper = Inject()
    providers: AiProviderMapper = Inject()
    policies: AiToolPolicyMapper = Inject()
    model_service: ModelService = Inject()

    @override
    def employee(self) -> int:
        session = self.security.require()
        if session.realm is not SecurityRealm.ACCOUNT or session.domain != "admin":
            raise ServiceException(Errors.SESSION_CHANGED)
        try:
            return SnowflakeId.parse_input(session.account_id)
        except PydanticCustomError:
            raise ServiceException(Errors.SESSION_CHANGED) from None

    @override
    def step_scope(self) -> AbstractAsyncContextManager:
        """模型等待可长于快照寿命。仅在两个独立操作之间按原身份重新取范围。"""
        try:
            self.access.current()
        except DataPermissionException as exc:
            if exc.error_code != DataPermissionErrorCodes.STALE:
                raise
            return self.access.enter(self.security.require())
        return nullcontext()

    @override
    def clock(self, dialect: str) -> ColumnElement[datetime]:
        """使用数据库所在的 UTC 时钟。确认条件在 UPDATE 执行时重新取时。"""
        match dialect:
            case "mysql" | "oceanbase":
                return func.utc_timestamp(type_=DateTime())
            case "postgresql" | "opengauss" | "kingbase":
                return func.timezone("UTC", func.clock_timestamp(), type_=DateTime())
            case "dm":
                return func.sys_extract_utc(func.current_timestamp(), type_=DateTime())
            case _:
                raise ServiceException(Errors.CONFIG_INVALID)

    @override
    async def now(self) -> datetime:
        async with self.database.read_session(force_primary=True) as session:
            return (
                await session.scalar(select(self.clock(session.sync_session.dialect_name)))
            ).replace(microsecond=0)

    async def _revision(self) -> str:
        version = (await self.policies.select_admin()).version
        data = [self.security.require().authorization_revision, version]
        return sha256(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        ).hexdigest()

    @override
    async def check_running(self, turn: Turn) -> int:
        """模型发包和写提案前校验当前会话、实时授权及本轮快照。"""
        owner = self.employee()
        policy = RoutePolicy(
            realm=SecurityRealm.ACCOUNT,
            domain="admin",
            permissions=("ai:chat:query", "ai:chat:send"),
            permission_mode="all",
        )
        if "send" not in await self.permissions.allowed_policies({"send": policy}):
            raise ServiceException(Errors.SESSION_CHANGED)
        msg = AiMessageDO
        conv = AiConversationDO
        result = await self.message_mapper.read_from_primary(
            select(msg.auth_revision)
            .join(conv, conv.id == msg.conversation_id)
            .where(
                conv.user_id == owner,
                conv.id == turn.conversation_id,
                conv.model_id == turn.model_id,
                conv.current_request_id == turn.request_id,
                msg.user_id == owner,
                msg.id == turn.message_id,
                msg.request_id == turn.request_id,
                msg.role == "assistant",
                msg.state == "running",
                msg.deadline_at > await self.now(),
            )
        )
        if result.scalar_one_or_none() != await self._revision():
            raise ServiceException(Errors.SESSION_CHANGED)
        return owner

    @override
    async def options(self) -> OptionsRespVO:
        self.employee()
        limits = await self.model_service.load_limits()
        model, provider = AiModelDO, AiProviderDO
        options = await self.models.read_from_primary(
            select(model.id, model.name, provider.name.label("provider_name"))
            .join(provider, model.provider_id == provider.id)
            .where(
                model.status == StatusEnum.ENABLE.code, provider.status == StatusEnum.ENABLE.code
            )
            .order_by(model.id)
        )
        return OptionsRespVO(
            enabled=limits.enabled,
            mode=limits.mode,
            models=[ModelOptionRespVO.model_validate(row) for row in options],
        )

    async def _enabled(self, model_id: int) -> tuple[Limits, int]:
        limits = await self.model_service.load_limits()
        if not limits.enabled:
            raise ServiceException(Errors.AI_DISABLED)
        model = await self.models.select_by_id(model_id)
        if model is None:
            raise ServiceException(Errors.MODEL_NOT_EXISTS)
        if model.status != StatusEnum.ENABLE.code:
            raise ServiceException(Errors.MODEL_DISABLED)
        provider = await self.providers.select_by_id(model.provider_id)
        if provider is None:
            raise ServiceException(Errors.PROVIDER_NOT_EXISTS)
        if provider.status != StatusEnum.ENABLE.code:
            raise ServiceException(Errors.PROVIDER_DISABLED)
        return limits, provider.id

    async def _existing(self, owner: int, req: ConversationCreateReqVO) -> int | None:
        conv = AiConversationDO
        with self.database.options(include_deleted=True):
            result = await self.conversations.read_from_primary(
                select(conv).where(conv.user_id == owner, conv.request_id == req.request_id)
            )
            row = result.scalar_one_or_none()
        if row is None:
            return None
        if row.deleted:
            raise ServiceException(Errors.CONVERSATION_NOT_EXISTS)
        if row.model_id != req.model_id:
            raise ServiceException(Errors.REQUEST_CONFLICT)
        return row.id

    @override
    async def create(self, req: ConversationCreateReqVO) -> int:
        owner = self.employee()
        existing = await self._existing(owner, req)
        if existing is not None:
            return existing
        try:
            async with self.database.transaction():
                await self._enabled(req.model_id)
                values = req.to_write_dict(fields={"model_id", "request_id"}, exclude_unset=False)
                row = await self.conversations.insert(AiConversationDO(user_id=owner, **values))
                return row.id
        except DatabaseException as exc:
            if exc.error_code != DatabaseErrorCodes.UNIQUE_VIOLATION:
                raise
            existing = await self._existing(owner, req)
            if existing is None:
                raise
            return existing

    @override
    async def page(self, req: ConversationPageReqVO) -> PageResult[ConversationRespVO]:
        conv = AiConversationDO
        async with self.database.transaction():
            page = await self.conversations.paginate_query(
                select(conv)
                .where(conv.user_id == self.employee())
                .order_by(conv.update_time.desc(), conv.id.desc()),
                req,
            )
            models = await self.models.select_by_ids({row.model_id for row in page.items})
            names = {model.id: model.name for model in models}
            if not page.items:
                return PageResult.empty(page.total)
            msg = AiMessageDO
            first = (
                select(func.min(msg.id))
                .where(
                    msg.user_id == self.employee(),
                    msg.role == "user",
                    msg.conversation_id.in_([row.id for row in page.items]),
                )
                .group_by(msg.conversation_id)
            )
            rows = await self.message_mapper.read(
                select(msg.conversation_id, func.substr(msg.text, 1, 40)).where(msg.id.in_(first))
            )
            titles = dict(rows.all())
            return page.map(
                lambda row: ConversationRespVO(
                    id=row.id,
                    model_id=row.model_id,
                    model_name=names[row.model_id],
                    title=titles.get(row.id),
                    update_time=row.update_time,
                )
            )

    async def _assistant(
        self, owner: int, conversation_id: int, request_id: str
    ) -> AiMessageDO | None:
        msg = AiMessageDO
        result = await self.message_mapper.read_from_primary(
            select(msg).where(
                msg.user_id == owner,
                msg.conversation_id == conversation_id,
                msg.request_id == request_id,
                msg.role == "assistant",
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    def _status(
        reply: AiMessageDO, action: AiActionDO | None, now: datetime
    ) -> tuple[TurnState, int | None]:
        """GET 只投影超时状态。下一次写入时才在对话行锁下封存。"""
        if reply.state == "running" and now >= reply.deadline_at:
            return "unknown", Errors.RESULT_UNKNOWN.code
        if action is not None:
            if action.state == "pending" and now >= action.expires_at:
                return "completed", Errors.ACTION_EXPIRED.code
            if action.state == "executing" and now >= action.execute_until:
                return "unknown", Errors.RESULT_UNKNOWN.code
        return reply.state, reply.error_code

    def _view(
        self, row: AiMessageDO, reply: AiMessageDO, action: AiActionDO | None, now: datetime
    ) -> MessageRespVO:
        state, code = self._status(reply, action, now)
        return MessageRespVO(
            id=row.id,
            conversation_id=row.conversation_id,
            request_id=row.request_id,
            role=row.role,
            text="" if row.text is None else row.text,
            create_time=row.create_time,
            state=state,
            error_code=code,
            error_text=self.receipts.errors.resolve(code),
            action_id=None if action is None else action.id,
        )

    @override
    async def messages(self, req: HistoryQueryReqVO) -> PageResult[MessageRespVO]:
        owner = self.employee()
        msg, conv = AiMessageDO, AiConversationDO
        async with self.database.transaction():
            if not await self.conversations.count(
                conv.id == req.conversation_id, conv.user_id == owner
            ):
                raise ServiceException(Errors.CONVERSATION_NOT_EXISTS)
            query = select(msg).where(
                msg.user_id == owner, msg.conversation_id == req.conversation_id
            )
            page = await self.message_mapper.paginate_query(query.order_by(msg.id.desc()), req)
            if not page.items:
                return PageResult.empty(page.total)
            # 一页可能只含提问，仍取同一轮 assistant 的权威状态。
            result = await self.message_mapper.read(
                query.where(
                    msg.request_id.in_({row.request_id for row in page.items}),
                    msg.role == "assistant",
                )
            )
            replies = {row.request_id: row for row in result.scalars()}
            rows = await self.actions.select_list(
                AiActionDO.user_id == owner,
                AiActionDO.message_id.in_([row.id for row in replies.values()]),
            )
            actions = {row.message_id: row for row in rows}
            now = await self.now()
            items = []
            for row in page.items:
                reply = replies[row.request_id]
                items.append(self._view(row, reply, actions.get(reply.id), now))
            return PageResult(items=items, total=page.total)

    @override
    async def turn(
        self, req: TurnKeyReqVO, now: datetime
    ) -> tuple[MessageRespVO, AiActionDO | None]:
        owner = self.employee()
        msg, conv = AiMessageDO, AiConversationDO
        result = await self.message_mapper.read_from_primary(
            select(msg, AiActionDO)
            .join(conv, conv.id == msg.conversation_id)
            .outerjoin(
                AiActionDO, (AiActionDO.message_id == msg.id) & (AiActionDO.user_id == owner)
            )
            .where(
                conv.user_id == owner,
                msg.user_id == owner,
                msg.conversation_id == req.conversation_id,
                msg.request_id == req.request_id,
                msg.role == "assistant",
            )
        )
        pair = result.one_or_none()
        if pair is None:
            raise ServiceException(Errors.TURN_NOT_EXISTS)
        reply, action = pair
        return self._view(reply, reply, action, now), action

    async def _lock(self, identifier: int, owner: int) -> AiConversationDO:
        row = await self.conversations.select_owned_for_update(identifier, owner)
        if row is None:
            raise ServiceException(Errors.CONVERSATION_NOT_EXISTS)
        return row

    async def _idle(self, conv: AiConversationDO, *, deleting: bool) -> None:
        if conv.current_request_id is None:
            return
        owner = conv.user_id
        reply = await self._assistant(owner, conv.id, conv.current_request_id)
        if reply is None:
            raise ServiceException(Errors.TURN_NOT_EXISTS)
        if reply.state not in {"running", "waiting"}:
            return
        action = None
        if reply.state == "waiting":
            row = AiActionDO
            action = (
                await self.actions.execute(
                    select(row)
                    .where(row.message_id == reply.id, row.user_id == owner)
                    .with_for_update()
                )
            ).scalar_one()
        state, code = self._status(reply, action, await self.now())
        if state in {"running", "waiting"}:
            if deleting and action is not None and action.state == "pending":
                raise ServiceException(Errors.DELETE_PENDING)
            raise ServiceException(Errors.TURN_BUSY)
        if action is not None:
            # 执行超时永久保留原决定和占用证据，不能再取得执行资格。
            expired = action.state == "pending"
            changed = await self.actions.update_by_condition(
                {
                    "state": "expired" if expired else "unknown",
                    "outcome": "not_executed" if expired else "unknown",
                    "error_code": code,
                },
                row.id == action.id,
                row.user_id == owner,
                row.state == action.state,
            )
            if changed != 1:
                raise ServiceException(Errors.TURN_BUSY)
        msg = AiMessageDO
        changed = await self.message_mapper.update_by_condition(
            {"state": state, "error_code": code},
            msg.id == reply.id,
            msg.user_id == owner,
            msg.state == reply.state,
        )
        if changed != 1:
            raise ServiceException(Errors.TURN_BUSY)

    async def _history(
        self, conv: AiConversationDO, revision: str, remaining: int
    ) -> tuple[HistoryMessage, ...]:
        """成对读取最近的可见全文。引擎再按完整请求（含工具定义）裁减。"""
        reply = AiMessageDO
        question = aliased(AiMessageDO)
        action = AiActionDO
        stmt = (
            select(reply.id, reply.text, question.text, action)
            .select_from(reply)
            .join(
                question,
                (question.conversation_id == reply.conversation_id)
                & (question.request_id == reply.request_id),
            )
            .outerjoin(action, (action.message_id == reply.id) & (action.user_id == conv.user_id))
            .where(
                reply.user_id == conv.user_id,
                question.user_id == conv.user_id,
                reply.conversation_id == conv.id,
                reply.role == "assistant",
                question.role == "user",
                ((reply.state == "completed") & reply.text.is_not(None)) | action.id.is_not(None),
                reply.auth_revision == revision,
                question.auth_revision == revision,
            )
            .order_by(reply.id.desc())
        )
        history = []
        now = None
        base = stmt
        while remaining > 0:
            batch = (await self.message_mapper.read(stmt.limit(16))).all()
            for _, answer, text, row in batch:
                if row is not None:
                    if now is None:
                        now = await self.now()
                    answer = self.receipts.history(row, now)
                remaining -= len(text.encode()) + len(answer.encode())
                if remaining < 0:
                    break
                history.extend(
                    (
                        HistoryMessage(role="assistant", text=answer),
                        HistoryMessage(role="user", text=text),
                    )
                )
            if len(batch) < 16:
                break
            stmt = base.where(reply.id < batch[-1][0])
        return tuple(reversed(history))

    @override
    async def begin(self, req: ChatSendReqVO) -> Turn:
        owner = self.employee()
        async with self.database.transaction():
            conv = await self._lock(req.conversation_id, owner)
            digest = sha256(
                json.dumps(
                    [conv.id, conv.model_id, req.text, owner],
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode()
            ).hexdigest()
            previous = await self._assistant(owner, conv.id, req.request_id)
            if previous is not None:
                if previous.request_hash != digest:
                    raise ServiceException(Errors.REQUEST_CONFLICT)
                raise ServiceException(Errors.REQUEST_EXISTS)
            await self._idle(conv, deleting=False)
            limits, provider_id = await self._enabled(conv.model_id)
            revision = await self._revision()
            history = await self._history(conv, revision, limits.max_input_bytes)
            fields = dict(
                user_id=owner,
                conversation_id=conv.id,
                request_id=req.request_id,
                request_hash=digest,
                deadline_at=await self.now() + timedelta(seconds=limits.turn_seconds),
                auth_revision=revision,
                state="running",
            )
            question = AiMessageDO(**fields, role="user", text=req.text)
            reply = AiMessageDO(**fields, role="assistant")
            await self.message_mapper.insert_batch([question, reply])
            row = AiConversationDO
            changed = await self.conversations.update_by_condition(
                {"current_request_id": req.request_id},
                row.id == conv.id,
                row.user_id == owner,
                row.current_request_id == conv.current_request_id,
            )
            if changed != 1:
                raise ServiceException(Errors.TURN_BUSY)
            return Turn(
                conversation_id=conv.id,
                request_id=req.request_id,
                message_id=reply.id,
                model_id=conv.model_id,
                provider_id=provider_id,
                text=req.text,
                history=history,
                limits=limits,
            )

    @override
    async def finish(
        self, turn: Turn, state: TurnState, answer: str | None, code: int | None
    ) -> None:
        """只收尾本轮 running。提案保存和超时封存都优先于迟到的取消。"""
        owner = self.employee()
        msg = AiMessageDO
        async with self.step_scope(), self.database.transaction():
            changed = await self.message_mapper.update_by_condition(
                {"state": state, "text": answer, "error_code": code},
                msg.id == turn.message_id,
                msg.user_id == owner,
                msg.conversation_id == turn.conversation_id,
                msg.request_id == turn.request_id,
                msg.role == "assistant",
                msg.state == "running",
            )
            if changed != 1 and state == "completed":
                raise ServiceException(Errors.TURN_NOT_EXISTS)

    @override
    async def delete(self, identifier: int) -> None:
        owner = self.employee()
        async with self.database.transaction():
            conv = await self._lock(identifier, owner)
            await self._idle(conv, deleting=True)
            await self.message_mapper.soft_delete_by_condition(
                AiMessageDO.conversation_id == identifier, AiMessageDO.user_id == owner
            )
            changed = await self.conversations.soft_delete_by_condition(
                AiConversationDO.id == identifier, AiConversationDO.user_id == owner
            )
            if changed != 1:
                raise ServiceException(Errors.CONVERSATION_NOT_EXISTS)

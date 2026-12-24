from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.page import PageResult
from framework.common.schemas.request import IdReqVO
from framework.starter_ai.public import AiErrorCodes, AiException, Decision, ToolCallingEngine
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import RequestContext, Result, RoutePolicy
from module_ai.controller.admin.chat.vo.action_resp_vo import ActionRespVO
from module_ai.controller.admin.chat.vo.approve_req_vo import ApproveReqVO
from module_ai.controller.admin.chat.vo.chat_send_req_vo import ChatSendReqVO
from module_ai.controller.admin.chat.vo.conversation_create_req_vo import ConversationCreateReqVO
from module_ai.controller.admin.chat.vo.conversation_page_req_vo import ConversationPageReqVO
from module_ai.controller.admin.chat.vo.conversation_resp_vo import ConversationRespVO
from module_ai.controller.admin.chat.vo.history_query_req_vo import HistoryQueryReqVO
from module_ai.controller.admin.chat.vo.message_resp_vo import MessageRespVO
from module_ai.controller.admin.chat.vo.options_resp_vo import OptionsRespVO
from module_ai.controller.admin.chat.vo.reject_req_vo import RejectReqVO
from module_ai.controller.admin.chat.vo.turn_key_req_vo import TurnKeyReqVO
from module_ai.controller.admin.chat.vo.turn_resp_vo import TurnRespVO
from module_ai.framework.chat.chat_stream import ChatStream
from module_ai.framework.chat.error_text import ErrorText
from module_ai.service.action.action_service import ActionService
from module_ai.service.chat.chat_service import ChatService

chat_router = APIRouter(prefix="/chat", tags=["AI 助手 - 对话"])


class ChatController:
    @staticmethod
    def _engine() -> ToolCallingEngine:
        runtime = RequestContext.current().connection.app.state.ai
        if runtime is None or not runtime.is_ready:
            raise AiException(AiErrorCodes.ENGINE_UNAVAILABLE)
        return runtime.engine

    @staticmethod
    @chat_router.get("/options", summary="查询可用模型")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("ai:chat:query",),
        permission_mode="all",
    )
    async def options(
        service: ChatService = Depends(DiDependency(ChatService)),
    ) -> Result[OptionsRespVO]:
        return Result.success(data=await service.options())

    @staticmethod
    @chat_router.post("/create", summary="创建本人对话")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            "ai:chat:query",
            "ai:chat:send",
        ),
        permission_mode="all",
    )
    async def create(
        req: ConversationCreateReqVO,
        service: ChatService = Depends(DiDependency(ChatService)),
    ) -> Result[SnowflakeIdStr]:
        return Result.success(data=str(await service.create(req)))

    @staticmethod
    @chat_router.get("/page", summary="分页查询本人对话")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("ai:chat:query",),
        permission_mode="all",
    )
    async def page(
        req: ConversationPageReqVO = Query(),
        service: ChatService = Depends(DiDependency(ChatService)),
    ) -> Result[PageResult[ConversationRespVO]]:
        return Result.success(data=await service.page(req))

    @staticmethod
    @chat_router.get("/message-page", summary="分页查询本人消息")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("ai:chat:query",),
        permission_mode="all",
    )
    async def message_page(
        req: HistoryQueryReqVO = Query(),
        service: ChatService = Depends(DiDependency(ChatService)),
    ) -> Result[PageResult[MessageRespVO]]:
        return Result.success(data=await service.messages(req))

    @staticmethod
    @chat_router.get("/turn", summary="查询本人轮次")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("ai:chat:query",),
        permission_mode="all",
    )
    async def turn(
        req: TurnKeyReqVO = Query(),
        service: ActionService = Depends(DiDependency(ActionService)),
    ) -> Result[TurnRespVO]:
        return Result.success(data=await service.turn(req))

    @staticmethod
    @chat_router.post("/stream", summary="发送消息", status_code=200, response_class=ChatStream)
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            "ai:chat:query",
            "ai:chat:send",
        ),
        permission_mode="all",
    )
    async def stream(
        req: ChatSendReqVO,
        service: ChatService = Depends(DiDependency(ChatService)),
        errors: ErrorText = Depends(DiDependency(ErrorText)),
    ) -> ChatStream:
        engine = ChatController._engine()
        turn = await service.begin(req)
        return ChatStream(turn, engine, service, errors)

    @staticmethod
    @chat_router.get("/action", summary="查询本人操作")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("ai:chat:query",),
        permission_mode="all",
    )
    async def action(
        req: IdReqVO = Query(),
        service: ActionService = Depends(DiDependency(ActionService)),
    ) -> Result[ActionRespVO]:
        return Result.success(data=ActionRespVO.model_validate(await service.read(req.id)))

    @staticmethod
    @chat_router.post("/reject", summary="拒绝操作")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            "ai:chat:query",
            "ai:chat:send",
        ),
        permission_mode="all",
    )
    async def reject(
        req: RejectReqVO,
    ) -> Result[ActionRespVO]:
        decision = Decision.model_validate(req, from_attributes=True)
        receipt = await ChatController._engine().resume(decision)
        return Result.success(data=ActionRespVO.model_validate(receipt))

    @staticmethod
    @chat_router.post("/confirm", summary="批准操作")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            "ai:chat:query",
            "ai:chat:send",
            "ai:chat:confirm",
        ),
        permission_mode="all",
    )
    async def confirm(
        req: ApproveReqVO,
    ) -> Result[ActionRespVO]:
        decision = Decision.model_validate(req, from_attributes=True)
        receipt = await ChatController._engine().resume(decision)
        return Result.success(data=ActionRespVO.model_validate(receipt))

    @staticmethod
    @chat_router.delete("/delete", summary="删除本人对话")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            "ai:chat:query",
            "ai:chat:delete",
        ),
        permission_mode="all",
    )
    async def delete(
        req: IdReqVO = Query(),
        service: ChatService = Depends(DiDependency(ChatService)),
    ) -> Result[bool]:
        await service.delete(req.id)
        return Result.success(data=True)

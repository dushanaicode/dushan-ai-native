from fastapi import APIRouter, Depends, Query, Response

from framework.common.page import PageResult
from framework.common.schemas import BaseRequestVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_im.controller.admin.vo import ConversationPageReqVO, ConversationRespVO, OpenDirectReqVO
from module_im.definitions.constants.im_constants import ImConstants
from module_im.service.conversation.im_conversation_access_service import (
    ImConversationAccessService,
)

conversation_router = APIRouter(prefix="/conversation", tags=["IM - 单聊会话"])


class ConversationController:
    @staticmethod
    @conversation_router.post("/open-direct", summary="发起单聊")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.CHAT_USE,))
    @AccessLogPolicy(enabled=False)
    async def open_direct(
        response: Response,
        req: OpenDirectReqVO,
        _query: BaseRequestVO = Query(),
        service: ImConversationAccessService = Depends(DiDependency(ImConversationAccessService)),
    ) -> Result[ConversationRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.open_direct(req.peer_id))

    @staticmethod
    @conversation_router.get("/page", summary="获取会话分页")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.CHAT_USE,))
    @AccessLogPolicy(enabled=False)
    async def page(
        response: Response,
        req: ConversationPageReqVO = Query(),
        service: ImConversationAccessService = Depends(DiDependency(ImConversationAccessService)),
    ) -> Result[PageResult[ConversationRespVO]]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.page(req))

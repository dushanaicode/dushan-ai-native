from fastapi import APIRouter, Depends, Query, Response

from framework.common.schemas import BaseRequestVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_im.controller.admin.vo import (
    MessageListReqVO,
    MessageListRespVO,
    SendMessageReqVO,
    SendReceiptRespVO,
    SendResultReqVO,
)
from module_im.definitions.constants.im_constants import ImConstants
from module_im.service.message.im_message_service import ImMessageService

message_router = APIRouter(prefix="/message", tags=["IM - 单聊消息"])


class MessageController:
    @staticmethod
    @message_router.get("/list", summary="读取会话消息")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.CHAT_USE,))
    @AccessLogPolicy(enabled=False)
    async def history(
        response: Response,
        req: MessageListReqVO = Query(),
        service: ImMessageService = Depends(DiDependency(ImMessageService)),
    ) -> Result[MessageListRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.history(req))

    @staticmethod
    @message_router.post("/send", summary="发送文字消息")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.CHAT_USE,))
    @AccessLogPolicy(enabled=False)
    async def send(
        response: Response,
        req: SendMessageReqVO,
        _query: BaseRequestVO = Query(),
        service: ImMessageService = Depends(DiDependency(ImMessageService)),
    ) -> Result[SendReceiptRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.send(req))

    @staticmethod
    @message_router.get("/send-result", summary="核对本人发送结果")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.CHAT_USE,))
    @AccessLogPolicy(enabled=False)
    async def send_result(
        response: Response,
        req: SendResultReqVO = Query(),
        service: ImMessageService = Depends(DiDependency(ImMessageService)),
    ) -> Result[SendReceiptRespVO | None]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.send_result(req.request_id))

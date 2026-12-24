from fastapi import APIRouter, Depends, Query, Response

from framework.common.schemas import BaseRequestVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_im.controller.admin.vo import (
    MessageListReqVO,
    SendReceiptRespVO,
    SendResultReqVO,
)
from module_im.controller.service_vo import (
    ActionRespVO,
    Current,
    EnterReqVO,
    EnterRespVO,
    MemberTicketReqVO,
    ServiceHistoryRespVO,
    ServiceSendReqVO,
)
from module_im.service.desk.access import ServiceAccess
from module_im.service.desk.timeline import ServiceTimeline
from module_im.service.desk.workbench import ServiceWorkbench
from module_system.api.oauth2.oauth2_token_api import OAuth2TokenApi

service_router = APIRouter(tags=["IM - 会员客服"])


class MemberServiceController:
    @staticmethod
    @service_router.get("/service/message/list", summary="查询接待历史")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def history(
        response: Response,
        req: MessageListReqVO = Query(),
        service: ServiceTimeline = Depends(DiDependency(ServiceTimeline)),
    ) -> Result[ServiceHistoryRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.history(req))

    @staticmethod
    @service_router.get("/service/message/send-result", summary="核对发送结果")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def send_result(
        response: Response,
        req: SendResultReqVO = Query(),
        service: ServiceTimeline = Depends(DiDependency(ServiceTimeline)),
    ) -> Result[SendReceiptRespVO | None]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.send_result(req.request_id))

    @staticmethod
    @service_router.get("/service/action-result", summary="核对操作结果")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def action_result(
        response: Response,
        req: SendResultReqVO = Query(),
        service: ServiceTimeline = Depends(DiDependency(ServiceTimeline)),
    ) -> Result[ActionRespVO | None]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.action_result(req.request_id))

    @staticmethod
    @service_router.post("/service/message/send", summary="发送客服消息")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def send(
        response: Response,
        req: ServiceSendReqVO,
        _query: BaseRequestVO = Query(),
        service: ServiceTimeline = Depends(DiDependency(ServiceTimeline)),
    ) -> Result[SendReceiptRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.send(req))

    @staticmethod
    @service_router.get("/service/current", summary="查询本人接待状态")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def current(
        response: Response,
        req: BaseRequestVO = Query(),
        service: ServiceWorkbench = Depends(DiDependency(ServiceWorkbench)),
    ) -> Result[Current | None]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.current())

    @staticmethod
    @service_router.post("/service/enter", summary="提交咨询或重新进线")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def enter(
        response: Response,
        req: EnterReqVO,
        _query: BaseRequestVO = Query(),
        service: ServiceWorkbench = Depends(DiDependency(ServiceWorkbench)),
    ) -> Result[EnterRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.enter(req))

    @staticmethod
    @service_router.post("/websocket-ticket", summary="签发会员客服一次票")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def ticket(
        response: Response,
        req: MemberTicketReqVO,
        _query: BaseRequestVO = Query(),
        access: ServiceAccess = Depends(DiDependency(ServiceAccess)),
        service: OAuth2TokenApi = Depends(DiDependency(OAuth2TokenApi)),
    ) -> Result[str]:
        response.headers["Cache-Control"] = "no-store"
        await access.member(access.account("member"))
        return Result.success(data=await service.create_socket_ticket(req.audience))

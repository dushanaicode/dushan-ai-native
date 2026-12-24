from fastapi import APIRouter, Depends, Query, Response

from framework.common.schemas import BaseRequestVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_im.controller.admin.vo import (
    ConversationPageReqVO,
    MessageListReqVO,
    SendReceiptRespVO,
    SendResultReqVO,
)
from module_im.controller.service_vo import (
    ActionReqVO,
    ActionRespVO,
    AgentRespVO,
    LeaseReqVO,
    OnlineReqVO,
    ReplyReqVO,
    ServiceHistoryRespVO,
    ShiftRespVO,
    TransferReqVO,
    WorkbenchRespVO,
)
from module_im.definitions.constants.im_constants import ImConstants
from module_im.service.desk.dispatch import ServiceDispatch
from module_im.service.desk.timeline import ServiceTimeline
from module_im.service.desk.workbench import ServiceWorkbench

service_router = APIRouter(tags=["IM - 会员客服"])


class AgentServiceController:
    @staticmethod
    @service_router.get("/service/message/list", summary="查询接待历史")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.SERVE,))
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
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.SERVE,))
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
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.SERVE,))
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
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.SERVE,))
    @AccessLogPolicy(enabled=False)
    async def send(
        response: Response,
        req: ReplyReqVO,
        _query: BaseRequestVO = Query(),
        service: ServiceTimeline = Depends(DiDependency(ServiceTimeline)),
    ) -> Result[SendReceiptRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.send(req))

    @staticmethod
    @service_router.get("/service/workbench", summary="查询客服工作台")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.SERVE,))
    @AccessLogPolicy(enabled=False)
    async def workbench(
        response: Response,
        req: ConversationPageReqVO = Query(),
        service: ServiceWorkbench = Depends(DiDependency(ServiceWorkbench)),
    ) -> Result[WorkbenchRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.workbench(req))

    @staticmethod
    @service_router.post("/service/online", summary="上线")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.SERVE,))
    @AccessLogPolicy(enabled=False)
    async def online(
        response: Response,
        req: OnlineReqVO,
        _query: BaseRequestVO = Query(),
        service: ServiceDispatch = Depends(DiDependency(ServiceDispatch)),
    ) -> Result[ShiftRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.online(req.lease_version))

    @staticmethod
    @service_router.post("/service/heartbeat", summary="续期")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.SERVE,))
    @AccessLogPolicy(enabled=False)
    async def heartbeat(
        response: Response,
        req: LeaseReqVO,
        _query: BaseRequestVO = Query(),
        service: ServiceDispatch = Depends(DiDependency(ServiceDispatch)),
    ) -> Result[ShiftRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.heartbeat(req.lease_version))

    @staticmethod
    @service_router.post("/service/offline", summary="下线")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.SERVE,))
    @AccessLogPolicy(enabled=False)
    async def offline(
        response: Response,
        req: LeaseReqVO,
        _query: BaseRequestVO = Query(),
        service: ServiceDispatch = Depends(DiDependency(ServiceDispatch)),
    ) -> Result[ShiftRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.offline(req.lease_version))

    @staticmethod
    @service_router.post("/service/claim", summary="领取队首")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.SERVE,))
    @AccessLogPolicy(enabled=False)
    async def claim(
        response: Response,
        req: ActionReqVO,
        _query: BaseRequestVO = Query(),
        service: ServiceDispatch = Depends(DiDependency(ServiceDispatch)),
    ) -> Result[ActionRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.handle(req, "claim"))

    @staticmethod
    @service_router.get("/service/agents", summary="查询可转接客服")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.SERVE,))
    @AccessLogPolicy(enabled=False)
    async def agents(
        response: Response,
        _query: BaseRequestVO = Query(),
        service: ServiceDispatch = Depends(DiDependency(ServiceDispatch)),
    ) -> Result[list[AgentRespVO]]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.agents())

    @staticmethod
    @service_router.post("/service/transfer", summary="转接给指定客服")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.SERVE,))
    @AccessLogPolicy(enabled=False)
    async def transfer(
        response: Response,
        req: TransferReqVO,
        _query: BaseRequestVO = Query(),
        service: ServiceDispatch = Depends(DiDependency(ServiceDispatch)),
    ) -> Result[ActionRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.handle(req, "transfer"))

    @staticmethod
    @service_router.post("/service/end", summary="结束接待")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.SERVE,))
    @AccessLogPolicy(enabled=False)
    async def end(
        response: Response,
        req: ActionReqVO,
        _query: BaseRequestVO = Query(),
        service: ServiceDispatch = Depends(DiDependency(ServiceDispatch)),
    ) -> Result[ActionRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.handle(req, "end"))

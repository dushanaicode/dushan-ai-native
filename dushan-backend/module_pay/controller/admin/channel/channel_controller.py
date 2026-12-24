from fastapi import APIRouter, Depends, Query, Response

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_pay.controller.admin.app.vo.pay_status_req_vo import PayStatusReqVO
from module_pay.controller.admin.channel.vo.pay_channel_create_req_vo import PayChannelCreateReqVO
from module_pay.controller.admin.channel.vo.pay_channel_page_req_vo import PayChannelPageReqVO
from module_pay.controller.admin.channel.vo.pay_channel_page_resp_vo import PayChannelPageRespVO
from module_pay.controller.admin.channel.vo.pay_channel_resp_vo import PayChannelRespVO
from module_pay.controller.admin.channel.vo.pay_channel_update_req_vo import PayChannelUpdateReqVO
from module_pay.controller.app.order.vo.pay_id_req_vo import PayIdReqVO
from module_pay.definitions.constants.pay_permissions import PayPermissions as Perm
from module_pay.service.pay_config_service import PayConfigService

channel_router = APIRouter(prefix="/channel", tags=["渠道 / Channels"])


class ChannelController:
    @staticmethod
    @channel_router.get("/page", summary="分页查询支付渠道")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=(Perm.CHANNEL_QUERY,))
    @AccessLogPolicy(enabled=False)
    async def page(
        response: Response,
        req: PayChannelPageReqVO = Query(),
        config: PayConfigService = Depends(DiDependency(PayConfigService)),
    ) -> Result[PayChannelPageRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await config.channels(req))

    @staticmethod
    @channel_router.get("/get", summary="查看支付渠道")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=(Perm.CHANNEL_QUERY,))
    @AccessLogPolicy(enabled=False)
    async def get(
        response: Response,
        req: PayIdReqVO = Query(),
        config: PayConfigService = Depends(DiDependency(PayConfigService)),
    ) -> Result[PayChannelRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await config.channel(req.id))

    @staticmethod
    @channel_router.post("/create", summary="创建支付渠道")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.CHANNEL_QUERY,
            Perm.CHANNEL_CREATE,
            Perm.APP_QUERY,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def create(
        response: Response,
        req: PayChannelCreateReqVO,
        config: PayConfigService = Depends(DiDependency(PayConfigService)),
    ) -> Result[PayChannelRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await config.create_channel(req))

    @staticmethod
    @channel_router.put("/update", summary="修改支付渠道")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.CHANNEL_QUERY,
            Perm.CHANNEL_UPDATE,
            Perm.APP_QUERY,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def update(
        response: Response,
        req: PayChannelUpdateReqVO,
        config: PayConfigService = Depends(DiDependency(PayConfigService)),
    ) -> Result[PayChannelRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await config.update_channel(req))

    @staticmethod
    @channel_router.put("/update-status", summary="启用或停用支付渠道")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.CHANNEL_QUERY,
            Perm.CHANNEL_UPDATE_STATUS,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def update_status(
        response: Response,
        req: PayStatusReqVO,
        config: PayConfigService = Depends(DiDependency(PayConfigService)),
    ) -> Result[PayChannelRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await config.update_channel(req))

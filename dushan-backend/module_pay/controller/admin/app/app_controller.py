from fastapi import APIRouter, Depends, Query, Response

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_pay.controller.admin.app.vo.pay_app_page_req_vo import PayAppPageReqVO
from module_pay.controller.admin.app.vo.pay_app_resp_vo import PayAppRespVO
from module_pay.controller.admin.app.vo.pay_app_update_req_vo import PayAppUpdateReqVO
from module_pay.controller.admin.app.vo.pay_status_req_vo import PayStatusReqVO
from module_pay.controller.app.order.vo.pay_id_req_vo import PayIdReqVO
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO
from module_pay.definitions.constants.pay_permissions import PayPermissions as Perm
from module_pay.service.pay_config_service import PayConfigService

app_router = APIRouter(prefix="/app", tags=["支付应用 / Payment apps"])


class AppController:
    @staticmethod
    @app_router.get("/page", summary="分页查询支付应用")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=(Perm.APP_QUERY,))
    @AccessLogPolicy(enabled=False)
    async def page(
        response: Response,
        req: PayAppPageReqVO = Query(),
        config: PayConfigService = Depends(DiDependency(PayConfigService)),
    ) -> Result[PayPageRespVO[PayAppRespVO]]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await config.apps(req))

    @staticmethod
    @app_router.get("/get", summary="查看支付应用")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=(Perm.APP_QUERY,))
    @AccessLogPolicy(enabled=False)
    async def get(
        response: Response,
        req: PayIdReqVO = Query(),
        config: PayConfigService = Depends(DiDependency(PayConfigService)),
    ) -> Result[PayAppRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await config.app(req.id))

    @staticmethod
    @app_router.put("/update", summary="修改支付应用")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.APP_QUERY,
            Perm.APP_UPDATE,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def update(
        response: Response,
        req: PayAppUpdateReqVO,
        config: PayConfigService = Depends(DiDependency(PayConfigService)),
    ) -> Result[PayAppRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await config.update_app(req))

    @staticmethod
    @app_router.put("/update-status", summary="启用或停用支付应用")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.APP_QUERY,
            Perm.APP_UPDATE_STATUS,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def update_status(
        response: Response,
        req: PayStatusReqVO,
        config: PayConfigService = Depends(DiDependency(PayConfigService)),
    ) -> Result[PayAppRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await config.update_app(req))

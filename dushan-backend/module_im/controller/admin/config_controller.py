from fastapi import APIRouter, Depends, Query, Response

from framework.common.schemas import BaseRequestVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_im.controller.admin.vo import ImConfigRespVO, ImConfigSaveReqVO
from module_im.definitions.constants.im_constants import ImConstants
from module_im.service.config.im_config_service import ImConfigService

config_router = APIRouter(prefix="/config", tags=["IM - 接待配置"])


class ImConfigController:
    @staticmethod
    @config_router.get("/get", summary="查看 IM 配置")
    @RoutePolicy(
        domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.CONFIG_QUERY,)
    )
    @AccessLogPolicy(enabled=False)
    async def get_config(
        response: Response,
        _query: BaseRequestVO = Query(),
        service: ImConfigService = Depends(DiDependency(ImConfigService)),
    ) -> Result[ImConfigRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.get_config())

    @staticmethod
    @config_router.put("/save", summary="保存 IM 配置")
    @RoutePolicy(
        domain="admin",
        realm=SecurityRealm.ACCOUNT,
        permissions=(ImConstants.CONFIG_QUERY, ImConstants.CONFIG_SAVE),
    )
    @AccessLogPolicy(enabled=False)
    async def save_config(
        response: Response,
        req: ImConfigSaveReqVO,
        _query: BaseRequestVO = Query(),
        service: ImConfigService = Depends(DiDependency(ImConfigService)),
    ) -> Result[bool]:
        response.headers["Cache-Control"] = "no-store"
        await service.save_config(req)
        return Result.success(data=True)

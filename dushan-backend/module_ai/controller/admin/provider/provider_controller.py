from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.page import PageResult
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_ai.controller.admin.provider.vo.protocol_resp_vo import ProtocolRespVO
from module_ai.controller.admin.provider.vo.provider_create_req_vo import ProviderCreateReqVO
from module_ai.controller.admin.provider.vo.provider_page_req_vo import ProviderPageReqVO
from module_ai.controller.admin.provider.vo.provider_resp_vo import ProviderRespVO
from module_ai.controller.admin.provider.vo.provider_rotate_req_vo import ProviderRotateReqVO
from module_ai.controller.admin.provider.vo.provider_update_req_vo import ProviderUpdateReqVO
from module_ai.controller.admin.provider.vo.version_status_req_vo import VersionStatusReqVO
from module_ai.service.provider.provider_service import ProviderService

provider_router = APIRouter(prefix="/provider", tags=["AI 助手 - 供应商"])


class ProviderController:
    @staticmethod
    @provider_router.get("/protocol-list", summary="查询协议列表供应商")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        roles=("super_admin",),
        permissions=("ai:provider:query",),
        permission_mode="all",
    )
    async def protocol_list(
        service: ProviderService = Depends(DiDependency(ProviderService)),
    ) -> Result[list[ProtocolRespVO]]:
        return Result.success(data=await service.protocol_list())

    @staticmethod
    @provider_router.get("/page", summary="分页查询供应商")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        roles=("super_admin",),
        permissions=("ai:provider:query",),
        permission_mode="all",
    )
    async def page(
        req: ProviderPageReqVO = Query(),
        service: ProviderService = Depends(DiDependency(ProviderService)),
    ) -> Result[PageResult[ProviderRespVO]]:
        return Result.success(data=await service.page(req))

    @staticmethod
    @provider_router.post("/create", summary="新增供应商")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        roles=("super_admin",),
        permissions=("ai:provider:query", "ai:provider:create"),
        permission_mode="all",
    )
    async def create(
        req: ProviderCreateReqVO,
        service: ProviderService = Depends(DiDependency(ProviderService)),
    ) -> Result[SnowflakeIdStr]:
        return Result.success(data=str(await service.create(req)))

    @staticmethod
    @provider_router.put("/update", summary="修改供应商")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        roles=("super_admin",),
        permissions=("ai:provider:query", "ai:provider:update"),
        permission_mode="all",
    )
    async def update(
        req: ProviderUpdateReqVO,
        service: ProviderService = Depends(DiDependency(ProviderService)),
    ) -> Result[bool]:
        await service.update(req)
        return Result.success(data=True)

    @staticmethod
    @provider_router.put("/update-status", summary="启停供应商")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        roles=("super_admin",),
        permissions=("ai:provider:query", "ai:provider:update"),
        permission_mode="all",
    )
    async def update_status(
        req: VersionStatusReqVO,
        service: ProviderService = Depends(DiDependency(ProviderService)),
    ) -> Result[bool]:
        await service.update_status(req)
        return Result.success(data=True)

    @staticmethod
    @provider_router.put("/rotate-key", summary="更换地址与密钥供应商")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        roles=("super_admin",),
        permissions=("ai:provider:query", "ai:provider:update", "ai:provider:rotate"),
        permission_mode="all",
    )
    async def rotate_key(
        req: ProviderRotateReqVO,
        service: ProviderService = Depends(DiDependency(ProviderService)),
    ) -> Result[bool]:
        await service.rotate_key(req)
        return Result.success(data=True)

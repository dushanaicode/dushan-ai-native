from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.page import PageResult
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_ai.controller.admin.model.vo.model_create_req_vo import ModelCreateReqVO
from module_ai.controller.admin.model.vo.model_page_req_vo import ModelPageReqVO
from module_ai.controller.admin.model.vo.model_resp_vo import ModelRespVO
from module_ai.controller.admin.model.vo.model_update_req_vo import ModelUpdateReqVO
from module_ai.controller.admin.provider.vo.version_status_req_vo import VersionStatusReqVO
from module_ai.service.model.model_service import ModelService

model_router = APIRouter(prefix="/model", tags=["AI 助手 - 模型"])


class ModelController:
    @staticmethod
    @model_router.get("/page", summary="分页查询模型")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        roles=("super_admin",),
        permissions=("ai:model:query",),
        permission_mode="all",
    )
    async def page(
        req: ModelPageReqVO = Query(),
        service: ModelService = Depends(DiDependency(ModelService)),
    ) -> Result[PageResult[ModelRespVO]]:
        return Result.success(data=await service.page(req))

    @staticmethod
    @model_router.post("/create", summary="新增模型")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        roles=("super_admin",),
        permissions=("ai:model:query", "ai:model:create"),
        permission_mode="all",
    )
    async def create(
        req: ModelCreateReqVO,
        service: ModelService = Depends(DiDependency(ModelService)),
    ) -> Result[SnowflakeIdStr]:
        return Result.success(data=str(await service.create(req)))

    @staticmethod
    @model_router.put("/update", summary="修改模型")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        roles=("super_admin",),
        permissions=("ai:model:query", "ai:model:update"),
        permission_mode="all",
    )
    async def update(
        req: ModelUpdateReqVO,
        service: ModelService = Depends(DiDependency(ModelService)),
    ) -> Result[bool]:
        await service.update(req)
        return Result.success(data=True)

    @staticmethod
    @model_router.put("/update-status", summary="启停模型")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        roles=("super_admin",),
        permissions=("ai:model:query", "ai:model:update"),
        permission_mode="all",
    )
    async def update_status(
        req: VersionStatusReqVO,
        service: ModelService = Depends(DiDependency(ModelService)),
    ) -> Result[bool]:
        await service.update_status(req)
        return Result.success(data=True)

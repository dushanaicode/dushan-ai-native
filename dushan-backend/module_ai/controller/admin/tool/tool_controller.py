from fastapi import APIRouter, Depends

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_ai.controller.admin.tool.vo.catalog_resp_vo import CatalogRespVO
from module_ai.controller.admin.tool.vo.policy_update_req_vo import PolicyUpdateReqVO
from module_ai.service.tool.tool_service import ToolService

tool_router = APIRouter(prefix="/tool", tags=["AI 助手 - 接口授权"])


class ToolController:
    @staticmethod
    @tool_router.get("/list", summary="查询接口目录及授权")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        roles=("super_admin",),
        permissions=("ai:tool:query",),
        permission_mode="all",
    )
    async def list_tools(
        service: ToolService = Depends(DiDependency(ToolService)),
    ) -> Result[CatalogRespVO]:
        return Result.success(data=await service.catalog())

    @staticmethod
    @tool_router.put("/update", summary="整体保存接口授权")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        roles=("super_admin",),
        permissions=("ai:tool:query", "ai:tool:update"),
        permission_mode="all",
    )
    async def update(
        req: PolicyUpdateReqVO,
        service: ToolService = Depends(DiDependency(ToolService)),
    ) -> Result[bool]:
        await service.update(req)
        return Result.success(data=True)

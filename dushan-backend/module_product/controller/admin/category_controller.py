from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseRequestVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_product.controller.admin.vo.category_create_req_vo import CategoryCreateReqVO
from module_product.controller.admin.vo.category_resp_vo import CategoryRespVO
from module_product.controller.admin.vo.category_update_req_vo import CategoryUpdateReqVO
from module_product.controller.admin.vo.delete_req_vo import DeleteReqVO
from module_product.service.product_data_service import ProductDataService

category_router = APIRouter(prefix="/category", tags=["商品中心 - 分类"])


class CategoryController:
    @staticmethod
    @category_router.get("/list", summary="查询分类列表")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:category:query",),
        permission_mode="all",
    )
    async def list_category(
        req: BaseRequestVO = Query(),
        service: ProductDataService = Depends(DiDependency(ProductDataService)),
    ) -> Result[list[CategoryRespVO]]:
        return Result.success(data=await service.list_category())

    @staticmethod
    @category_router.post("/create", summary="新增分类")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:category:query", "product:category:create"),
        permission_mode="all",
    )
    async def create_category(
        req: CategoryCreateReqVO,
        service: ProductDataService = Depends(DiDependency(ProductDataService)),
    ) -> Result[SnowflakeIdStr]:
        return Result.success(data=str(await service.create_category(req)))

    @staticmethod
    @category_router.put("/update", summary="编辑分类")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:category:query", "product:category:update"),
        permission_mode="all",
    )
    async def update_category(
        req: CategoryUpdateReqVO,
        service: ProductDataService = Depends(DiDependency(ProductDataService)),
    ) -> Result[bool]:
        await service.update_category(req)
        return Result.success(data=True)

    @staticmethod
    @category_router.delete("/delete", summary="删除分类")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:category:query", "product:category:delete"),
        permission_mode="all",
    )
    async def delete_category(
        req: DeleteReqVO = Query(),
        service: ProductDataService = Depends(DiDependency(ProductDataService)),
    ) -> Result[bool]:
        await service.delete_category(req)
        return Result.success(data=True)

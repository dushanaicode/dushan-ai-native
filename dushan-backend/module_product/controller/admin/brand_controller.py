from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.page import PageResult
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_product.controller.admin.vo.brand_create_req_vo import BrandCreateReqVO
from module_product.controller.admin.vo.brand_page_req_vo import BrandPageReqVO
from module_product.controller.admin.vo.brand_resp_vo import BrandRespVO
from module_product.controller.admin.vo.brand_update_req_vo import BrandUpdateReqVO
from module_product.controller.admin.vo.delete_req_vo import DeleteReqVO
from module_product.service.product_data_service import ProductDataService

brand_router = APIRouter(prefix="/brand", tags=["商品中心 - 品牌"])


class BrandController:
    @staticmethod
    @brand_router.get("/page", summary="分页查询品牌")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:brand:query",),
        permission_mode="all",
    )
    async def page_brand(
        req: BrandPageReqVO = Query(),
        service: ProductDataService = Depends(DiDependency(ProductDataService)),
    ) -> Result[PageResult[BrandRespVO]]:
        return Result.success(data=await service.page_brand(req))

    @staticmethod
    @brand_router.post("/create", summary="新增品牌")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:brand:query", "product:brand:create"),
        permission_mode="all",
    )
    async def create_brand(
        req: BrandCreateReqVO,
        service: ProductDataService = Depends(DiDependency(ProductDataService)),
    ) -> Result[SnowflakeIdStr]:
        return Result.success(data=str(await service.create_brand(req)))

    @staticmethod
    @brand_router.put("/update", summary="编辑品牌")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:brand:query", "product:brand:update"),
        permission_mode="all",
    )
    async def update_brand(
        req: BrandUpdateReqVO,
        service: ProductDataService = Depends(DiDependency(ProductDataService)),
    ) -> Result[bool]:
        await service.update_brand(req)
        return Result.success(data=True)

    @staticmethod
    @brand_router.delete("/delete", summary="删除品牌")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:brand:query", "product:brand:delete"),
        permission_mode="all",
    )
    async def delete_brand(
        req: DeleteReqVO = Query(),
        service: ProductDataService = Depends(DiDependency(ProductDataService)),
    ) -> Result[bool]:
        await service.delete_brand(req)
        return Result.success(data=True)

from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.page import PageResult
from framework.common.schemas.request import IdReqVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_product.controller.admin.vo.delete_req_vo import DeleteReqVO
from module_product.controller.admin.vo.spu_create_req_vo import SpuCreateReqVO
from module_product.controller.admin.vo.spu_detail_resp_vo import SpuDetailRespVO
from module_product.controller.admin.vo.spu_page_req_vo import SpuPageReqVO
from module_product.controller.admin.vo.spu_resp_vo import SpuRespVO
from module_product.controller.admin.vo.spu_status_req_vo import SpuStatusReqVO
from module_product.controller.admin.vo.spu_update_req_vo import SpuUpdateReqVO
from module_product.service.product_catalog_service import ProductCatalogService
from module_product.service.product_spu_service import ProductSpuService

spu_router = APIRouter(prefix="/spu", tags=["商品中心 - 商品"])


class SpuController:
    @staticmethod
    @spu_router.get("/page", summary="分页查询商品")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:spu:query",),
        permission_mode="all",
    )
    async def page_spu(
        req: SpuPageReqVO = Query(),
        service: ProductCatalogService = Depends(DiDependency(ProductCatalogService)),
    ) -> Result[PageResult[SpuRespVO]]:
        return Result.success(data=await service.page_spu(req))

    @staticmethod
    @spu_router.get("/get", summary="查询商品详情")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:spu:query",),
        permission_mode="all",
    )
    async def get_spu(
        req: IdReqVO = Query(),
        service: ProductCatalogService = Depends(DiDependency(ProductCatalogService)),
    ) -> Result[SpuDetailRespVO]:
        return Result.success(data=await service.get_spu(req.id))

    @staticmethod
    @spu_router.post("/create", summary="新增商品")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            "product:spu:query",
            "product:spu:create",
            "product:category:query",
            "product:brand:query",
            "product:property:query",
        ),
        permission_mode="all",
    )
    async def create_spu(
        req: SpuCreateReqVO,
        service: ProductSpuService = Depends(DiDependency(ProductSpuService)),
    ) -> Result[SnowflakeIdStr]:
        return Result.success(data=str(await service.create_spu(req)))

    @staticmethod
    @spu_router.put("/update", summary="编辑商品")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            "product:spu:query",
            "product:spu:update",
            "product:category:query",
            "product:brand:query",
            "product:property:query",
        ),
        permission_mode="all",
    )
    async def update_spu(
        req: SpuUpdateReqVO,
        service: ProductSpuService = Depends(DiDependency(ProductSpuService)),
    ) -> Result[bool]:
        await service.update_spu(req)
        return Result.success(data=True)

    @staticmethod
    @spu_router.delete("/delete", summary="删除商品")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:spu:query", "product:spu:delete"),
        permission_mode="all",
    )
    async def delete_spu(
        req: DeleteReqVO = Query(),
        service: ProductSpuService = Depends(DiDependency(ProductSpuService)),
    ) -> Result[bool]:
        await service.delete_spu(req)
        return Result.success(data=True)

    @staticmethod
    @spu_router.put("/update-status", summary="商品上下架")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:spu:query", "product:spu:update-status"),
        permission_mode="all",
    )
    async def update_status_spu(
        req: SpuStatusReqVO,
        service: ProductSpuService = Depends(DiDependency(ProductSpuService)),
    ) -> Result[bool]:
        await service.update_status_spu(req)
        return Result.success(data=True)

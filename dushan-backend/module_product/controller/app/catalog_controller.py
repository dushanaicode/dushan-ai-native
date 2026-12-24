from fastapi import APIRouter, Depends, Query

from framework.common.page import PageResult
from framework.common.schemas import BaseRequestVO
from framework.common.schemas.request import IdReqVO
from framework.starter_di.public import DiDependency
from framework.starter_web.public import Result, RoutePolicy
from module_product.controller.app.vo.public_category_resp_vo import PublicCategoryRespVO
from module_product.controller.app.vo.public_spu_detail_resp_vo import PublicSpuDetailRespVO
from module_product.controller.app.vo.public_spu_page_req_vo import PublicSpuPageReqVO
from module_product.controller.app.vo.public_spu_resp_vo import PublicSpuRespVO
from module_product.service.product_catalog_service import ProductCatalogService
from module_system.api.auth.workload_api import WorkloadApi

catalog_router = APIRouter(prefix="/app-api/product", tags=["商品中心 - 公开目录"])


class CatalogController:
    @staticmethod
    @catalog_router.get("/category/tree", summary="查询分类树")
    @RoutePolicy.public()
    async def category_tree(
        req: BaseRequestVO = Query(),
        service: ProductCatalogService = Depends(DiDependency(ProductCatalogService)),
        workloads: WorkloadApi = Depends(DiDependency(WorkloadApi)),
    ) -> Result[list[PublicCategoryRespVO]]:
        async with workloads.scope("product.catalog.read"):
            return Result.success(data=await service.category_tree())

    @staticmethod
    @catalog_router.get("/spu/page", summary="分页查询商品")
    @RoutePolicy.public()
    async def public_page(
        req: PublicSpuPageReqVO = Query(),
        service: ProductCatalogService = Depends(DiDependency(ProductCatalogService)),
        workloads: WorkloadApi = Depends(DiDependency(WorkloadApi)),
    ) -> Result[PageResult[PublicSpuRespVO]]:
        async with workloads.scope("product.catalog.read"):
            return Result.success(data=await service.public_page(req))

    @staticmethod
    @catalog_router.get("/spu/get", summary="查询商品详情")
    @RoutePolicy.public()
    async def public_detail(
        req: IdReqVO = Query(),
        service: ProductCatalogService = Depends(DiDependency(ProductCatalogService)),
        workloads: WorkloadApi = Depends(DiDependency(WorkloadApi)),
    ) -> Result[PublicSpuDetailRespVO]:
        async with workloads.scope("product.catalog.read"):
            return Result.success(data=await service.public_detail(req.id))

from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.page import PageResult
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_product.controller.admin.vo.delete_req_vo import DeleteReqVO
from module_product.controller.admin.vo.property_create_req_vo import PropertyCreateReqVO
from module_product.controller.admin.vo.property_page_req_vo import PropertyPageReqVO
from module_product.controller.admin.vo.property_resp_vo import PropertyRespVO
from module_product.controller.admin.vo.property_update_req_vo import PropertyUpdateReqVO
from module_product.service.product_data_service import ProductDataService

property_router = APIRouter(prefix="/property", tags=["商品中心 - 规格属性"])


class PropertyController:
    @staticmethod
    @property_router.get("/page", summary="分页查询规格属性")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:property:query",),
        permission_mode="all",
    )
    async def page_property(
        req: PropertyPageReqVO = Query(),
        service: ProductDataService = Depends(DiDependency(ProductDataService)),
    ) -> Result[PageResult[PropertyRespVO]]:
        return Result.success(data=await service.page_property(req))

    @staticmethod
    @property_router.post("/create", summary="新增规格属性")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:property:query", "product:property:create"),
        permission_mode="all",
    )
    async def create_property(
        req: PropertyCreateReqVO,
        service: ProductDataService = Depends(DiDependency(ProductDataService)),
    ) -> Result[SnowflakeIdStr]:
        return Result.success(data=str(await service.create_property(req)))

    @staticmethod
    @property_router.put("/update", summary="编辑规格属性")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:property:query", "product:property:update"),
        permission_mode="all",
    )
    async def update_property(
        req: PropertyUpdateReqVO,
        service: ProductDataService = Depends(DiDependency(ProductDataService)),
    ) -> Result[bool]:
        await service.update_property(req)
        return Result.success(data=True)

    @staticmethod
    @property_router.delete("/delete", summary="删除规格属性")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("product:property:query", "product:property:delete"),
        permission_mode="all",
    )
    async def delete_property(
        req: DeleteReqVO = Query(),
        service: ProductDataService = Depends(DiDependency(ProductDataService)),
    ) -> Result[bool]:
        await service.delete_property(req)
        return Result.success(data=True)

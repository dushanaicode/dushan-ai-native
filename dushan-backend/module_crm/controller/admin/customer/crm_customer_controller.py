from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.page import PageResult
from framework.common.schemas.request import IdReqVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_crm.controller.admin.customer.vo.crm_customer_convert_req_vo import (
    CrmCustomerConvertReqVO,
)
from module_crm.controller.admin.customer.vo.crm_customer_create_req_vo import (
    CrmCustomerCreateReqVO,
)
from module_crm.controller.admin.customer.vo.crm_customer_detail_resp_vo import (
    CrmCustomerDetailRespVO,
)
from module_crm.controller.admin.customer.vo.crm_customer_page_req_vo import CrmCustomerPageReqVO
from module_crm.controller.admin.customer.vo.crm_customer_resp_vo import CrmCustomerRespVO
from module_crm.controller.admin.customer.vo.crm_customer_update_req_vo import (
    CrmCustomerUpdateReqVO,
)
from module_crm.service.customer.crm_customer_service import CrmCustomerService

crm_customer_controller = APIRouter(prefix="/customer", tags=["CRM - 客户跟进"])


class CrmCustomerController:
    @staticmethod
    @crm_customer_controller.get("/page", summary="查询档案")
    @RoutePolicy(
        permissions=("crm:customer:query",),
        permission_mode="all",
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
    )
    async def page_customers(
        req: CrmCustomerPageReqVO = Query(),
        service: CrmCustomerService = Depends(DiDependency(CrmCustomerService)),
    ) -> Result[PageResult[CrmCustomerRespVO]]:
        return Result.success(data=await service.page_customers(req))

    @staticmethod
    @crm_customer_controller.get("/get", summary="查看档案")
    @RoutePolicy(
        permissions=("crm:customer:query",),
        permission_mode="all",
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
    )
    async def get_customer(
        req: IdReqVO = Query(),
        service: CrmCustomerService = Depends(DiDependency(CrmCustomerService)),
    ) -> Result[CrmCustomerDetailRespVO]:
        return Result.success(data=await service.get_customer(req.id))

    @staticmethod
    @crm_customer_controller.post("/create", summary="新建线索")
    @RoutePolicy(
        permissions=("crm:customer:query", "crm:customer:create"),
        permission_mode="all",
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
    )
    async def create_customer(
        req: CrmCustomerCreateReqVO,
        service: CrmCustomerService = Depends(DiDependency(CrmCustomerService)),
    ) -> Result[SnowflakeIdStr]:
        return Result.success(data=await service.create_customer(req))

    @staticmethod
    @crm_customer_controller.put("/update", summary="编辑档案")
    @RoutePolicy(
        permissions=("crm:customer:query", "crm:customer:update"),
        permission_mode="all",
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
    )
    async def update_customer(
        req: CrmCustomerUpdateReqVO,
        service: CrmCustomerService = Depends(DiDependency(CrmCustomerService)),
    ) -> Result[bool]:
        await service.update_customer(req)
        return Result.success(data=True)

    @staticmethod
    @crm_customer_controller.put("/convert", summary="转为客户")
    @RoutePolicy(
        permissions=("crm:customer:query", "crm:customer:convert"),
        permission_mode="all",
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
    )
    async def convert_customer(
        req: CrmCustomerConvertReqVO,
        service: CrmCustomerService = Depends(DiDependency(CrmCustomerService)),
    ) -> Result[SnowflakeIdStr]:
        return Result.success(data=await service.convert_customer(req))

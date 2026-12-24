from fastapi import APIRouter, Depends

from framework.common.contracts import SnowflakeIdStr
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_crm.controller.admin.contact.vo.crm_contact_create_req_vo import CrmContactCreateReqVO
from module_crm.controller.admin.contact.vo.crm_contact_update_req_vo import CrmContactUpdateReqVO
from module_crm.service.customer.crm_customer_service import CrmCustomerService

crm_contact_controller = APIRouter(prefix="/contact", tags=["CRM - 客户跟进"])


class CrmContactController:
    @staticmethod
    @crm_contact_controller.post("/create", summary="新增联系人")
    @RoutePolicy(
        permissions=("crm:customer:query", "crm:contact:create"),
        permission_mode="all",
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
    )
    async def create_contact(
        req: CrmContactCreateReqVO,
        service: CrmCustomerService = Depends(DiDependency(CrmCustomerService)),
    ) -> Result[SnowflakeIdStr]:
        return Result.success(data=await service.create_contact(req))

    @staticmethod
    @crm_contact_controller.put("/update", summary="编辑联系人")
    @RoutePolicy(
        permissions=("crm:customer:query", "crm:contact:update"),
        permission_mode="all",
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
    )
    async def update_contact(
        req: CrmContactUpdateReqVO,
        service: CrmCustomerService = Depends(DiDependency(CrmCustomerService)),
    ) -> Result[bool]:
        await service.update_contact(req)
        return Result.success(data=True)

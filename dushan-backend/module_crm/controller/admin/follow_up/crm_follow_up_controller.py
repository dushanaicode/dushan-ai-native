from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.page import PageResult
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_crm.controller.admin.follow_up.vo.crm_follow_up_create_req_vo import (
    CrmFollowUpCreateReqVO,
)
from module_crm.controller.admin.follow_up.vo.crm_follow_up_page_req_vo import CrmFollowUpPageReqVO
from module_crm.controller.admin.follow_up.vo.crm_follow_up_resp_vo import CrmFollowUpRespVO
from module_crm.service.customer.crm_customer_service import CrmCustomerService

crm_follow_up_controller = APIRouter(prefix="/follow-up", tags=["CRM - 客户跟进"])


class CrmFollowUpController:
    @staticmethod
    @crm_follow_up_controller.get("/page", summary="查询跟进历史")
    @RoutePolicy(
        permissions=("crm:customer:query",),
        permission_mode="all",
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
    )
    async def page_follow_ups(
        req: CrmFollowUpPageReqVO = Query(),
        service: CrmCustomerService = Depends(DiDependency(CrmCustomerService)),
    ) -> Result[PageResult[CrmFollowUpRespVO]]:
        return Result.success(data=await service.page_follow_ups(req))

    @staticmethod
    @crm_follow_up_controller.post("/create", summary="追加跟进")
    @RoutePolicy(
        permissions=("crm:customer:query", "crm:follow-up:create"),
        permission_mode="all",
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
    )
    async def create_follow_up(
        req: CrmFollowUpCreateReqVO,
        service: CrmCustomerService = Depends(DiDependency(CrmCustomerService)),
    ) -> Result[SnowflakeIdStr]:
        return Result.success(data=await service.create_follow_up(req))

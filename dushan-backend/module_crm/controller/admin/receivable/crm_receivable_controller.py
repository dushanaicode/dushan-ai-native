from typing import Literal

from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.page import PageResult
from framework.common.schemas.request import IdReqVO
from framework.starter_di.public import DiDependency
from framework.starter_i18n.public import I18nTranslator
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, RequestContext, Result, RoutePolicy
from module_crm.controller.admin.receivable.vo.crm_receivable_create_req_vo import (
    CrmReceivableCreateReqVO,
)
from module_crm.controller.admin.receivable.vo.crm_receivable_page_req_vo import (
    CrmReceivablePageReqVO,
)
from module_crm.controller.admin.receivable.vo.crm_receivable_resp_vo import (
    CrmReceivableRespVO,
    CrmReceivableSubmittedRespVO,
)
from module_crm.controller.admin.receivable.vo.crm_receivable_settle_req_vo import (
    CrmReceivableSettleReqVO,
    CrmReceivableSubmitReqVO,
)
from module_crm.service.bpm.contracts import Direct
from module_crm.service.receivable.crm_receivable_service import CrmReceivableService

crm_receivable_controller = APIRouter(prefix="/receivable", tags=["CRM - 客户跟进"])


class CrmReceivableController:
    @staticmethod
    @crm_receivable_controller.get("/page", summary="查询应收款")
    @AccessLogPolicy(enabled=False)
    @RoutePolicy(
        permissions=("crm:customer:query", "crm:receivable:query"),
        permission_mode="all",
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
    )
    async def page_receivables(
        req: CrmReceivablePageReqVO = Query(),
        service: CrmReceivableService = Depends(DiDependency(CrmReceivableService)),
    ) -> Result[PageResult[CrmReceivableRespVO]]:
        return Result.success(data=await service.page_receivables(req))

    @staticmethod
    @crm_receivable_controller.post("/create", summary="登记应收款")
    @AccessLogPolicy(enabled=False)
    @RoutePolicy(
        permissions=("crm:customer:query", "crm:receivable:query", "crm:receivable:create"),
        permission_mode="all",
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
    )
    async def create_receivable(
        req: CrmReceivableCreateReqVO,
        service: CrmReceivableService = Depends(DiDependency(CrmReceivableService)),
    ) -> Result[SnowflakeIdStr]:
        return Result.success(data=await service.create_receivable(req))

    @staticmethod
    @crm_receivable_controller.put("/settle", summary="标记已收")
    @AccessLogPolicy(enabled=False)
    @RoutePolicy(
        permissions=("crm:customer:query", "crm:receivable:query", "crm:receivable:settle"),
        permission_mode="all",
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
    )
    async def settle_receivable(
        req: CrmReceivableSettleReqVO,
        service: CrmReceivableService = Depends(DiDependency(CrmReceivableService)),
        translator: I18nTranslator = Depends(DiDependency(I18nTranslator)),
    ) -> Result[Literal[True] | CrmReceivableSubmittedRespVO]:
        submission = (
            (req.rule_version, req.request_id)
            if isinstance(req, CrmReceivableSubmitReqVO)
            else None
        )
        result = await service.settle_receivable(req.id, submission)
        if isinstance(result, Direct):
            return Result.success(data=True)
        return Result.success(
            data=CrmReceivableSubmittedRespVO(
                result="SUBMITTED", instance_id=str(result.instance_id)
            ),
            message=translator.translate(
                "crm.bpm.submitted", RequestContext.current().accept_language, scope="crm"
            ),
        )

    @staticmethod
    @crm_receivable_controller.put("/void", summary="作废应收款")
    @AccessLogPolicy(enabled=False)
    @RoutePolicy(
        permissions=("crm:customer:query", "crm:receivable:query", "crm:receivable:void"),
        permission_mode="all",
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
    )
    async def void_receivable(
        req: IdReqVO, service: CrmReceivableService = Depends(DiDependency(CrmReceivableService))
    ) -> Result[bool]:
        await service.void_receivable(req.id)
        return Result.success(data=True)

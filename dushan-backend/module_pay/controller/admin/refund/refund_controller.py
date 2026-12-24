from fastapi import APIRouter, Depends, Query, Response

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_pay.api.refund.pay_refund_api import PayRefundApi
from module_pay.controller.admin.refund.vo.pay_refund_create_req_vo import PayRefundCreateReqVO
from module_pay.controller.admin.refund.vo.pay_refund_detail_resp_vo import PayRefundDetailRespVO
from module_pay.controller.admin.refund.vo.pay_refund_page_req_vo import PayRefundPageReqVO
from module_pay.controller.app.order.vo.pay_id_req_vo import PayIdReqVO
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.definitions.constants.pay_permissions import PayPermissions as Perm
from module_pay.service.pay_query_service import PayQueryService
from module_pay.service.pay_refund_service import PayRefundService

refund_router = APIRouter(prefix="/refund", tags=["退款 / Refunds"])


class RefundController:
    @staticmethod
    @refund_router.get("/page", summary="分页查询退款单")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=(Perm.REFUND_QUERY,))
    @AccessLogPolicy(enabled=False)
    async def page(
        response: Response,
        req: PayRefundPageReqVO = Query(),
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
    ) -> Result[PayPageRespVO[PayRefundDetailRespVO]]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.refund_page(req))

    @staticmethod
    @refund_router.get("/get", summary="查看退款单")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=(Perm.REFUND_QUERY,))
    @AccessLogPolicy(enabled=False)
    async def get(
        response: Response,
        req: PayIdReqVO = Query(),
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
    ) -> Result[PayRefundDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.refund(req.id))

    @staticmethod
    @refund_router.post("/create", summary="发起退款")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.REFUND_QUERY,
            Perm.REFUND_CREATE,
            Perm.ORDER_QUERY,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def create(
        response: Response,
        req: PayRefundCreateReqVO,
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
        api: PayRefundApi = Depends(DiDependency(PayRefundApi)),
    ) -> Result[PayRefundDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        created = await api.create_refund(
            "DEMO", req.order_id, req.biz_refund_no, req.amount_fen, req.reason_code, req.version
        )
        return Result.success(data=await query.refund(created.id))

    @staticmethod
    @refund_router.post("/sync", summary="同步退款单状态")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.REFUND_QUERY,
            Perm.REFUND_SYNC,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def sync(
        response: Response,
        req: PayVersionReqVO,
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
        refunds: PayRefundService = Depends(DiDependency(PayRefundService)),
    ) -> Result[PayRefundDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        await refunds.sync(req.id, req.version)
        return Result.success(data=await query.refund(req.id))

    @staticmethod
    @refund_router.post("/retry", summary="重新发起退款")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.REFUND_QUERY,
            Perm.REFUND_RETRY,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def retry(
        response: Response,
        req: PayVersionReqVO,
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
        refunds: PayRefundService = Depends(DiDependency(PayRefundService)),
    ) -> Result[PayRefundDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        await refunds.retry("DEMO", req.id, req.version)
        return Result.success(data=await query.refund(req.id))

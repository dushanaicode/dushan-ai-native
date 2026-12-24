from fastapi import APIRouter, Depends, Query, Response

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_pay.controller.app.order.vo.pay_id_req_vo import PayIdReqVO
from module_pay.controller.app.refund.vo.pay_refund_resp_vo import PayRefundRespVO
from module_pay.service.pay_query_service import PayQueryService

refund_router = APIRouter(prefix="/refund", tags=["退款 / Refunds"])


class RefundController:
    @staticmethod
    @refund_router.get("/get", summary="详情")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="member")
    @AccessLogPolicy(enabled=False)
    async def get(
        response: Response,
        req: PayIdReqVO = Query(),
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
    ) -> Result[PayRefundRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.member_refund(req.id))

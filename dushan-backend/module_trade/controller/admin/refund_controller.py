from fastapi import APIRouter, Depends, Query, Response

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_trade.controller.vo.trade_req_vo import (
    IdReqVO,
    RefundPageReqVO,
    ResumeRefundReqVO,
    RetryRefundReqVO,
    ReviewRefundReqVO,
)
from module_trade.controller.vo.trade_resp_vo import RefundDetailRespVO, RefundPageRespVO
from module_trade.definitions.constants.trade_permission_constants import TradePermissions as Perm
from module_trade.service.trade_command_service import TradeCommandService
from module_trade.service.trade_query_service import TradeQueryService

refund_router = APIRouter(prefix="/refund", tags=["商城交易 - 退款审核"])


class RefundController:
    @staticmethod
    @refund_router.get("/page", summary="分页查询会员的退款申请")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=Perm.REFUND_READ,
        permission_mode="all",
    )
    @AccessLogPolicy(enabled=False)
    async def page(
        response: Response,
        req: RefundPageReqVO = Query(),
        query: TradeQueryService = Depends(DiDependency(TradeQueryService)),
    ) -> Result[RefundPageRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.refund_page(req))

    @staticmethod
    @refund_router.get("/get", summary="查询退款申请详情")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=Perm.REFUND_READ,
        permission_mode="all",
    )
    @AccessLogPolicy(enabled=False)
    async def get(
        response: Response,
        req: IdReqVO = Query(),
        query: TradeQueryService = Depends(DiDependency(TradeQueryService)),
    ) -> Result[RefundDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.refund(int(req.id)))

    @staticmethod
    @refund_router.post("/review", summary="审核售后")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permissions=Perm.REVIEW, permission_mode="all"
    )
    @AccessLogPolicy(enabled=False)
    async def review(
        response: Response,
        req: ReviewRefundReqVO,
        command: TradeCommandService = Depends(DiDependency(TradeCommandService)),
    ) -> Result[RefundDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await command.review(req))

    @staticmethod
    @refund_router.post(
        "/resume",
        summary=(
            "核对原退款，查无记录时按原号首次建退 / "
            "Check the original refund and create it under the same reference if no record exists"
        ),
    )
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permissions=Perm.PAYOUT, permission_mode="all"
    )
    @AccessLogPolicy(enabled=False)
    async def resume(
        response: Response,
        req: ResumeRefundReqVO,
        command: TradeCommandService = Depends(DiDependency(TradeCommandService)),
    ) -> Result[RefundDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await command.payout(req))

    @staticmethod
    @refund_router.post("/retry", summary="重试失败退款")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permissions=Perm.RETRY, permission_mode="all"
    )
    @AccessLogPolicy(enabled=False)
    async def retry(
        response: Response,
        req: RetryRefundReqVO,
        command: TradeCommandService = Depends(DiDependency(TradeCommandService)),
    ) -> Result[RefundDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await command.payout(req))

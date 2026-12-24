from fastapi import APIRouter, Depends, Response

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_trade.controller.vo.trade_req_vo import ApplyRefundReqVO
from module_trade.controller.vo.trade_resp_vo import ApplyRefundRespVO
from module_trade.service.trade_command_service import TradeCommandService

refund_router = APIRouter(prefix="/refund", tags=["商城交易 - 我的售后"])


class RefundController:
    @staticmethod
    @refund_router.post("/apply", summary="申请售后")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="member")
    @AccessLogPolicy(enabled=False)
    async def apply(
        response: Response,
        req: ApplyRefundReqVO,
        command: TradeCommandService = Depends(DiDependency(TradeCommandService)),
    ) -> Result[ApplyRefundRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await command.apply(req))

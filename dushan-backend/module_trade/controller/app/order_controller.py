from fastapi import APIRouter, Depends, Query, Response

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_trade.controller.vo.trade_req_vo import (
    CancelOrderReqVO,
    CreateOrderReqVO,
    IdReqVO,
    MemberOrderPageReqVO,
    OrderActionReqVO,
)
from module_trade.controller.vo.trade_resp_vo import (
    CreateOrderRespVO,
    MemberOrderDetailRespVO,
    MemberOrderPageRespVO,
)
from module_trade.service.trade_command_service import TradeCommandService
from module_trade.service.trade_query_service import TradeQueryService

order_router = APIRouter(prefix="/order", tags=["商城交易 - 我的订单"])


class OrderController:
    @staticmethod
    @order_router.get("/page", summary="分页查询我的订单")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="member")
    @AccessLogPolicy(enabled=False)
    async def page(
        response: Response,
        req: MemberOrderPageReqVO = Query(),
        query: TradeQueryService = Depends(DiDependency(TradeQueryService)),
    ) -> Result[MemberOrderPageRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.member_page(req))

    @staticmethod
    @order_router.get("/get", summary="查询我的订单详情")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="member")
    @AccessLogPolicy(enabled=False)
    async def get(
        response: Response,
        req: IdReqVO = Query(),
        query: TradeQueryService = Depends(DiDependency(TradeQueryService)),
    ) -> Result[MemberOrderDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.member_order(int(req.id)))

    @staticmethod
    @order_router.post("/create", summary="创建订单")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="member")
    @AccessLogPolicy(enabled=False)
    async def create(
        response: Response,
        req: CreateOrderReqVO,
        command: TradeCommandService = Depends(DiDependency(TradeCommandService)),
    ) -> Result[CreateOrderRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await command.create(req))

    @staticmethod
    @order_router.post("/cancel", summary="取消订单")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="member")
    @AccessLogPolicy(enabled=False)
    async def cancel(
        response: Response,
        req: CancelOrderReqVO,
        command: TradeCommandService = Depends(DiDependency(TradeCommandService)),
    ) -> Result[MemberOrderDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await command.member_cancel(req))

    @staticmethod
    @order_router.post("/receive", summary="确认收货")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="member")
    @AccessLogPolicy(enabled=False)
    async def receive(
        response: Response,
        req: OrderActionReqVO,
        command: TradeCommandService = Depends(DiDependency(TradeCommandService)),
    ) -> Result[MemberOrderDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await command.receive(req))

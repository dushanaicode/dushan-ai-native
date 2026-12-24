from fastapi import APIRouter, Depends, Query, Response

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_trade.controller.vo.trade_req_vo import (
    AdminOrderPageReqVO,
    CancelOrderReqVO,
    CompleteOrderReqVO,
    IdReqVO,
    OrderActionReqVO,
    ReleaseOrderReqVO,
    ShipOrderReqVO,
)
from module_trade.controller.vo.trade_resp_vo import AdminOrderDetailRespVO, AdminOrderPageRespVO
from module_trade.definitions.constants.trade_permission_constants import TradePermissions as Perm
from module_trade.service.trade_command_service import TradeCommandService
from module_trade.service.trade_query_service import TradeQueryService

order_router = APIRouter(prefix="/order", tags=["商城交易 - 订单"])


class OrderController:
    @staticmethod
    @order_router.get("/page", summary="分页查询商城订单")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=Perm.ORDER_READ,
        permission_mode="all",
    )
    @AccessLogPolicy(enabled=False)
    async def page(
        response: Response,
        req: AdminOrderPageReqVO = Query(),
        query: TradeQueryService = Depends(DiDependency(TradeQueryService)),
    ) -> Result[AdminOrderPageRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.order_page(req))

    @staticmethod
    @order_router.get("/get", summary="查看商城订单")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=Perm.ORDER_READ,
        permission_mode="all",
    )
    @AccessLogPolicy(enabled=False)
    async def get(
        response: Response,
        req: IdReqVO = Query(),
        query: TradeQueryService = Depends(DiDependency(TradeQueryService)),
    ) -> Result[AdminOrderDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.order(int(req.id)))

    @staticmethod
    @order_router.post("/claim", summary="领取订单")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(*Perm.ORDER_READ, Perm.ORDER_CLAIM),
        permission_mode="all",
    )
    @AccessLogPolicy(enabled=False)
    async def claim(
        response: Response,
        req: OrderActionReqVO,
        command: TradeCommandService = Depends(DiDependency(TradeCommandService)),
    ) -> Result[AdminOrderDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        detail, _ = await command.fulfill(req)
        return Result.success(data=detail)

    @staticmethod
    @order_router.post("/release", summary="解除领取或接手订单")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(*Perm.ORDER_READ, Perm.ORDER_RELEASE),
        permission_mode="all",
    )
    @AccessLogPolicy(enabled=False)
    async def release(
        response: Response,
        req: ReleaseOrderReqVO,
        command: TradeCommandService = Depends(DiDependency(TradeCommandService)),
    ) -> Result[AdminOrderDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        detail, handover = await command.fulfill(req)
        if handover:
            return Result.success(data=detail, message="请先与原办理人确认没有寄出")
        return Result.success(data=detail)

    @staticmethod
    @order_router.post("/ship", summary="登记发货")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(*Perm.ORDER_READ, Perm.ORDER_SHIP),
        permission_mode="all",
    )
    @AccessLogPolicy(enabled=False)
    async def ship(
        response: Response,
        req: ShipOrderReqVO,
        command: TradeCommandService = Depends(DiDependency(TradeCommandService)),
    ) -> Result[AdminOrderDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        detail, _ = await command.fulfill(req)
        return Result.success(data=detail)

    @staticmethod
    @order_router.post("/complete", summary="登记开通")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(*Perm.ORDER_READ, Perm.ORDER_COMPLETE),
        permission_mode="all",
    )
    @AccessLogPolicy(enabled=False)
    async def complete(
        response: Response,
        req: CompleteOrderReqVO,
        command: TradeCommandService = Depends(DiDependency(TradeCommandService)),
    ) -> Result[AdminOrderDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        detail, _ = await command.fulfill(req)
        return Result.success(data=detail)

    @staticmethod
    @order_router.post("/cancel", summary="取消订单")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permissions=Perm.CANCEL, permission_mode="all"
    )
    @AccessLogPolicy(enabled=False)
    async def cancel(
        response: Response,
        req: CancelOrderReqVO,
        command: TradeCommandService = Depends(DiDependency(TradeCommandService)),
    ) -> Result[AdminOrderDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await command.cancel(req))

from fastapi import APIRouter, Depends, Query, Response

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_pay.controller.admin.order.vo.mock_pay_req_vo import MockPayReqVO
from module_pay.controller.admin.order.vo.pay_order_detail_resp_vo import PayOrderDetailRespVO
from module_pay.controller.admin.order.vo.pay_order_page_req_vo import PayOrderPageReqVO
from module_pay.controller.admin.order.vo.pay_order_summary_resp_vo import PayOrderSummaryRespVO
from module_pay.controller.app.order.vo.pay_id_req_vo import PayIdReqVO
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.definitions.constants.pay_permissions import PayPermissions as Perm
from module_pay.service.pay_order_service import PayOrderService
from module_pay.service.pay_query_service import PayQueryService

order_router = APIRouter(prefix="/order", tags=["支付单 / Payment records"])


mock_order_router = APIRouter(prefix=order_router.prefix, tags=order_router.tags)


class OrderController:
    @staticmethod
    @order_router.get("/page", summary="分页查询支付单")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=(Perm.ORDER_QUERY,))
    @AccessLogPolicy(enabled=False)
    async def page(
        response: Response,
        req: PayOrderPageReqVO = Query(),
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
    ) -> Result[PayPageRespVO[PayOrderSummaryRespVO]]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.order_page(req))

    @staticmethod
    @order_router.get("/get", summary="查看支付单")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=(Perm.ORDER_QUERY,))
    @AccessLogPolicy(enabled=False)
    async def get(
        response: Response,
        req: PayIdReqVO = Query(),
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
    ) -> Result[PayOrderDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.order(req.id))

    @staticmethod
    @order_router.post("/sync", summary="同步支付单状态")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.ORDER_QUERY,
            Perm.ORDER_SYNC,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def sync(
        response: Response,
        req: PayVersionReqVO,
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
        orders: PayOrderService = Depends(DiDependency(PayOrderService)),
    ) -> Result[PayOrderDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        await orders.sync(req, member=False, close=False)
        return Result.success(data=await query.order(req.id))

    @staticmethod
    @order_router.post("/close", summary="关闭支付单")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.ORDER_QUERY,
            Perm.ORDER_CLOSE,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def close(
        response: Response,
        req: PayVersionReqVO,
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
        orders: PayOrderService = Depends(DiDependency(PayOrderService)),
    ) -> Result[PayOrderDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        await orders.sync(req, member=False, close=True)
        return Result.success(data=await query.order(req.id))

    @staticmethod
    @mock_order_router.post("/mock-pay", summary="模拟支付单付款")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(Perm.ORDER_QUERY, Perm.ORDER_MOCK_PAY),
    )
    @AccessLogPolicy(enabled=False)
    async def mock_pay(
        response: Response,
        req: MockPayReqVO,
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
        orders: PayOrderService = Depends(DiDependency(PayOrderService)),
    ) -> Result[PayOrderDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        await orders.mock_pay(req)
        return Result.success(data=await query.order(req.id))

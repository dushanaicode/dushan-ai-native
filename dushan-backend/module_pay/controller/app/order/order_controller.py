from fastapi import APIRouter, Depends, Query, Response

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_pay.controller.app.order.vo.pay_id_req_vo import PayIdReqVO
from module_pay.controller.app.order.vo.pay_order_resp_vo import PayOrderRespVO
from module_pay.controller.app.order.vo.pay_page_req_vo import PayPageReqVO
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO
from module_pay.controller.app.order.vo.pay_submit_req_vo import PaySubmitReqVO
from module_pay.controller.app.order.vo.pay_submit_resp_vo import PaySubmitRespVO
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.service.pay_order_service import PayOrderService
from module_pay.service.pay_query_service import PayQueryService

order_router = APIRouter(prefix="/order", tags=["支付单 / Payment records"])


class OrderController:
    @staticmethod
    @order_router.get("/page", summary="分页")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="member")
    @AccessLogPolicy(enabled=False)
    async def page(
        response: Response,
        req: PayPageReqVO = Query(),
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
    ) -> Result[PayPageRespVO[PayOrderRespVO]]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.member_page(req))

    @staticmethod
    @order_router.get("/get", summary="详情")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="member")
    @AccessLogPolicy(enabled=False)
    async def get(
        response: Response,
        req: PayIdReqVO = Query(),
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
    ) -> Result[PayOrderRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.member_order(req.id))

    @staticmethod
    @order_router.post("/submit", summary="提交")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="member")
    @AccessLogPolicy(enabled=False)
    async def submit(
        response: Response,
        req: PaySubmitReqVO,
        orders: PayOrderService = Depends(DiDependency(PayOrderService)),
    ) -> Result[PaySubmitRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await orders.submit(req))

    @staticmethod
    @order_router.post("/sync", summary="同步")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="member")
    @AccessLogPolicy(enabled=False)
    async def sync(
        response: Response,
        req: PayVersionReqVO,
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
        orders: PayOrderService = Depends(DiDependency(PayOrderService)),
    ) -> Result[PayOrderRespVO]:
        response.headers["Cache-Control"] = "no-store"
        await orders.sync(req, member=True, close=False)
        return Result.success(data=await query.member_order(req.id))

    @staticmethod
    @order_router.post("/close", summary="关闭")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="member")
    @AccessLogPolicy(enabled=False)
    async def close(
        response: Response,
        req: PayVersionReqVO,
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
        orders: PayOrderService = Depends(DiDependency(PayOrderService)),
    ) -> Result[PayOrderRespVO]:
        response.headers["Cache-Control"] = "no-store"
        await orders.sync(req, member=True, close=True)
        return Result.success(data=await query.member_order(req.id))

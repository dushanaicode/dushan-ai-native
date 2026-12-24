from fastapi import APIRouter, Depends, Query, Response

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_pay.controller.admin.demo_order.vo.pay_demo_order_create_req_vo import (
    PayDemoOrderCreateReqVO,
)
from module_pay.controller.admin.demo_order.vo.pay_demo_order_mock_pay_req_vo import (
    PayDemoOrderMockPayReqVO,
)
from module_pay.controller.admin.demo_order.vo.pay_demo_order_page_req_vo import (
    PayDemoOrderPageReqVO,
)
from module_pay.controller.admin.demo_order.vo.pay_demo_order_refund_req_vo import (
    PayDemoOrderRefundReqVO,
)
from module_pay.controller.admin.demo_order.vo.pay_demo_order_resp_vo import PayDemoOrderRespVO
from module_pay.controller.admin.refund.vo.pay_refund_summary_resp_vo import PayRefundSummaryRespVO
from module_pay.controller.app.order.vo.pay_id_req_vo import PayIdReqVO
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO
from module_pay.definitions.constants.pay_permissions import PayPermissions as Perm
from module_pay.service.pay_demo_order_service import PayDemoOrderService

demo_order_router = APIRouter(prefix="/demo-order", tags=["示例订单 / Demo orders"])
mock_pay_router = APIRouter(prefix="/demo-order", tags=["示例订单 / Demo orders"])


class DemoOrderController:
    @staticmethod
    @demo_order_router.get("/page", summary="分页查询示例订单")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=(Perm.DEMO_ORDER_QUERY,))
    @AccessLogPolicy(enabled=False)
    async def page(
        response: Response,
        req: PayDemoOrderPageReqVO = Query(),
        demo: PayDemoOrderService = Depends(DiDependency(PayDemoOrderService)),
    ) -> Result[PayPageRespVO[PayDemoOrderRespVO]]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await demo.page(req))

    @staticmethod
    @demo_order_router.get("/get", summary="查看示例订单")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=(Perm.DEMO_ORDER_QUERY,))
    @AccessLogPolicy(enabled=False)
    async def get(
        response: Response,
        req: PayIdReqVO = Query(),
        demo: PayDemoOrderService = Depends(DiDependency(PayDemoOrderService)),
    ) -> Result[PayDemoOrderRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await demo.get(req.id))

    @staticmethod
    @demo_order_router.post("/create", summary="创建示例订单")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.DEMO_ORDER_QUERY,
            Perm.DEMO_ORDER_CREATE,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def create(
        response: Response,
        req: PayDemoOrderCreateReqVO,
        demo: PayDemoOrderService = Depends(DiDependency(PayDemoOrderService)),
    ) -> Result[PayDemoOrderRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await demo.create(req))

    @staticmethod
    @demo_order_router.post("/refund", summary="示例订单全额退款")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.DEMO_ORDER_QUERY,
            Perm.REFUND_QUERY,
            Perm.REFUND_CREATE,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def refund(
        response: Response,
        req: PayDemoOrderRefundReqVO,
        demo: PayDemoOrderService = Depends(DiDependency(PayDemoOrderService)),
    ) -> Result[PayRefundSummaryRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await demo.refund(req))

    @staticmethod
    @mock_pay_router.post("/mock-pay", summary="模拟支付示例订单")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.DEMO_ORDER_QUERY,
            Perm.DEMO_ORDER_MOCK_PAY,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def mock_pay(
        response: Response,
        req: PayDemoOrderMockPayReqVO,
        demo: PayDemoOrderService = Depends(DiDependency(PayDemoOrderService)),
    ) -> Result[PayDemoOrderRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await demo.mock_pay(req))

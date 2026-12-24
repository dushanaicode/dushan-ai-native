from typing import Protocol, runtime_checkable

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
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO


@runtime_checkable
class PayDemoOrderService(Protocol):
    async def page(self, req: PayDemoOrderPageReqVO) -> PayPageRespVO[PayDemoOrderRespVO]: ...

    async def get(self, identifier: int) -> PayDemoOrderRespVO: ...

    async def create(self, req: PayDemoOrderCreateReqVO) -> PayDemoOrderRespVO: ...

    async def refund(self, req: PayDemoOrderRefundReqVO) -> PayRefundSummaryRespVO: ...

    async def mock_pay(self, req: PayDemoOrderMockPayReqVO) -> PayDemoOrderRespVO: ...

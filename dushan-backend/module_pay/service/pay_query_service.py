from typing import Protocol, runtime_checkable

from module_pay.controller.admin.notice.vo.pay_notice_detail_resp_vo import PayNoticeDetailRespVO
from module_pay.controller.admin.notice.vo.pay_notice_page_req_vo import PayNoticePageReqVO
from module_pay.controller.admin.notice.vo.pay_notice_resp_vo import PayNoticeRespVO
from module_pay.controller.admin.order.vo.pay_order_detail_resp_vo import PayOrderDetailRespVO
from module_pay.controller.admin.order.vo.pay_order_page_req_vo import PayOrderPageReqVO
from module_pay.controller.admin.order.vo.pay_order_summary_resp_vo import PayOrderSummaryRespVO
from module_pay.controller.admin.refund.vo.pay_refund_detail_resp_vo import PayRefundDetailRespVO
from module_pay.controller.admin.refund.vo.pay_refund_page_req_vo import PayRefundPageReqVO
from module_pay.controller.app.order.vo.pay_order_resp_vo import PayOrderRespVO
from module_pay.controller.app.order.vo.pay_page_req_vo import PayPageReqVO
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO
from module_pay.controller.app.refund.vo.pay_refund_resp_vo import PayRefundRespVO


@runtime_checkable
class PayQueryService(Protocol):
    async def member_page(self, req: PayPageReqVO) -> PayPageRespVO[PayOrderRespVO]: ...

    async def member_order(self, identifier: int) -> PayOrderRespVO: ...

    async def member_refund(self, identifier: int) -> PayRefundRespVO: ...

    async def order_page(self, req: PayOrderPageReqVO) -> PayPageRespVO[PayOrderSummaryRespVO]: ...

    async def order(self, identifier: int) -> PayOrderDetailRespVO: ...

    async def refund(self, identifier: int) -> PayRefundDetailRespVO: ...

    async def refund_page(
        self, req: PayRefundPageReqVO
    ) -> PayPageRespVO[PayRefundDetailRespVO]: ...

    async def notice(self, identifier: int) -> PayNoticeRespVO: ...

    async def notice_detail(self, identifier: int) -> PayNoticeDetailRespVO: ...

    async def notice_page(self, req: PayNoticePageReqVO) -> PayPageRespVO[PayNoticeRespVO]: ...

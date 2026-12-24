from module_pay.controller.admin.order.vo.pay_attempt_resp_vo import PayAttemptRespVO
from module_pay.controller.admin.order.vo.pay_order_summary_resp_vo import PayOrderSummaryRespVO
from module_pay.controller.admin.order.vo.pay_receipt_resp_vo import PayReceiptRespVO
from module_pay.controller.admin.refund.vo.pay_refund_summary_resp_vo import PayRefundSummaryRespVO
from module_pay.definitions.constants.pay_types import Code


class PayOrderDetailRespVO(PayOrderSummaryRespVO):
    attempts: list[PayAttemptRespVO]
    receipts: list[PayReceiptRespVO]
    refund: PayRefundSummaryRespVO | None
    review_code: Code | None

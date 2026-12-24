from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.definitions.constants.pay_types import RequestKey, Version
from module_pay.definitions.enums.refund_reason_enum import RefundReason


class PayDemoOrderRefundReqVO(PayVersionReqVO, validate_by_name=False):
    order_version: Version
    biz_refund_no: RequestKey
    reason_code: RefundReason

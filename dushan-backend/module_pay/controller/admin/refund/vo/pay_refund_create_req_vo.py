from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from module_pay.definitions.constants.pay_types import AmountFen, RequestKey, Version
from module_pay.definitions.enums.refund_reason_enum import RefundReason


class PayRefundCreateReqVO(BaseRequestVO, validate_by_name=False):
    order_id: SnowflakeIdInput
    biz_refund_no: RequestKey
    amount_fen: AmountFen
    reason_code: RefundReason
    version: Version

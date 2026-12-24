from pydantic import ConfigDict

from framework.common.schemas import BaseDTO
from module_pay.definitions.constants.pay_types import (
    AmountFen,
    Currency,
    Identifier,
    RequestKey,
    UtcTime,
    Version,
)
from module_pay.definitions.enums.refund_reason_enum import RefundReason
from module_pay.definitions.enums.refund_state_enum import RefundState


class PayRefundRespDTO(BaseDTO):
    model_config = ConfigDict(frozen=True)
    id: Identifier
    order_id: Identifier
    biz_refund_no: RequestKey
    amount_fen: AmountFen
    currency: Currency
    reason_code: RefundReason
    state: RefundState
    refunded_at: UtcTime | None
    version: Version

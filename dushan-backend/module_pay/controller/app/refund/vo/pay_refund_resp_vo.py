from typing import Self

from pydantic import model_validator

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_pay.definitions.constants.pay_types import AmountFen, Currency, UtcTime
from module_pay.definitions.enums.refund_state_enum import RefundState


class PayRefundRespVO(BaseVO):
    id: SnowflakeIdStr
    order_id: SnowflakeIdStr
    amount_fen: AmountFen
    currency: Currency
    state: RefundState
    refunded_at: UtcTime | None

    @model_validator(mode="after")
    def check_refund_time(self) -> Self:
        if (self.refunded_at is not None) != (self.state == RefundState.SUCCESS):
            raise ValueError("pay.refund.refunded_at")
        return self

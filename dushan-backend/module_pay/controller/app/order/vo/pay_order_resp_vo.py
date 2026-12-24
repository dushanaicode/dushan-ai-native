from typing import Self

from pydantic import StrictBool, model_validator

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_pay.definitions.constants.pay_types import (
    AmountFen,
    Currency,
    Subject,
    UtcTime,
    Version,
)
from module_pay.definitions.enums.attempt_state_enum import AttemptState
from module_pay.definitions.enums.order_state_enum import OrderState
from module_pay.definitions.enums.product_enum import Product


class PayOrderRespVO(BaseVO):
    id: SnowflakeIdStr
    subject: Subject
    amount_fen: AmountFen
    currency: Currency
    state: OrderState
    expires_at: UtcTime
    paid_at: UtcTime | None
    version: Version
    products: list[Product]
    attempt_id: SnowflakeIdStr | None
    attempt_state: AttemptState | None
    product: Product | None
    can_submit: StrictBool
    can_close: StrictBool
    review_required: StrictBool
    refund_id: SnowflakeIdStr | None

    @model_validator(mode="after")
    def check_snapshot(self) -> Self:
        if not (
            (self.attempt_id is None) == (self.attempt_state is None) == (self.product is None)
        ):
            raise ValueError("pay.order.attempt")
        if (self.paid_at is not None) != (
            self.state in (OrderState.PAID, OrderState.REFUNDING, OrderState.REFUNDED)
        ):
            raise ValueError("pay.order.paid_at")
        if self.state in (OrderState.REFUNDING, OrderState.REFUNDED) and self.refund_id is None:
            raise ValueError("pay.order.refund_id")
        if self.can_close and self.state != OrderState.OPEN:
            raise ValueError("pay.error.not_cancellable")
        if self.can_submit != bool(self.products) or len(set(self.products)) != len(self.products):
            raise ValueError("pay.order.products")
        if self.can_submit and (
            self.state != OrderState.OPEN
            or self.review_required
            or self.attempt_state
            in (
                AttemptState.PREPARED,
                AttemptState.SENDING,
                AttemptState.WAITING,
                AttemptState.CLOSING,
                AttemptState.UNKNOWN,
            )
        ):
            raise ValueError("pay.error.not_payable")
        return self

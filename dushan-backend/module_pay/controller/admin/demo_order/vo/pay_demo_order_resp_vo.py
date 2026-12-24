from typing import Self

from pydantic import StrictBool, model_validator

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_pay.definitions.constants.pay_types import AmountFen, Subject, UtcTime, Version
from module_pay.definitions.enums.order_state_enum import OrderState
from module_pay.definitions.enums.product_enum import Product


class PayDemoOrderRespVO(BaseVO):
    id: SnowflakeIdStr
    member_id: SnowflakeIdStr
    member_nickname: str | None
    title: Subject
    amount_fen: AmountFen
    pay_order_id: SnowflakeIdStr
    paid: StrictBool
    refunded: StrictBool
    version: Version
    create_time: UtcTime
    order_state: OrderState
    order_version: Version
    attempt_id: SnowflakeIdStr | None
    product: Product | None
    review_required: StrictBool
    refund_id: SnowflakeIdStr | None
    can_mock_pay: StrictBool
    can_refund: StrictBool

    @model_validator(mode="after")
    def check_snapshot(self) -> Self:
        if self.refunded and not self.paid:
            raise ValueError("pay.error.demo_conflict")
        if (self.attempt_id is None) != (self.product is None):
            raise ValueError("pay.order.attempt")
        if self.can_mock_pay and (
            self.product != Product.MOCK
            or self.order_state != OrderState.OPEN
            or self.review_required
            or self.paid
        ):
            raise ValueError("pay.error.mock_mark_denied")
        if self.can_refund and (
            not self.paid
            or self.refunded
            or self.review_required
            or self.order_state != OrderState.PAID
        ):
            raise ValueError("pay.error.not_refundable")
        return self

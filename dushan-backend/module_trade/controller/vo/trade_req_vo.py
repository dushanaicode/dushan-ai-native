from typing import Annotated, Literal, Self

from pydantic import BeforeValidator, Field, RootModel, TypeAdapter, model_validator

from framework.common.contracts import DateTimeRangeInput
from framework.common.page import PageQuery
from module_pay.definitions.constants.pay_types import AmountFen, RequestKey, Version
from module_pay.definitions.enums.refund_reason_enum import RefundReason
from module_trade.controller.vo.trade_field_vo import (
    Fulfillment,
    Id,
    OrderState,
    Quantity,
    ReceiverVO,
    RefundState,
    Text64,
    Text128,
    Text256,
    Utc,
    WireVO,
)


class CreateOrderReqVO(WireVO):
    request_key: RequestKey
    spu_id: Id
    sku_id: Id
    spu_version: Version
    quantity: Quantity
    expected_unit_price_fen: AmountFen
    fulfillment_type: Fulfillment
    delivery_target: Text128 | None
    receiver: ReceiverVO | None

    @model_validator(mode="after")
    def check_purchase(self) -> Self:
        manual = self.fulfillment_type == "MANUAL"
        provided = self.delivery_target is not None, self.receiver is not None
        if provided != (manual, not manual):
            raise ValueError("delivery")
        if manual and self.quantity != 1:
            raise ValueError("quantity")
        if self.quantity * self.expected_unit_price_fen > 9_999_999_999:
            raise ValueError("amount")
        return self


class IdReqVO(WireVO):
    id: Id


class OrderActionReqVO(IdReqVO):
    version: Version


class CancelOrderReqVO(OrderActionReqVO):
    pay_version: Version


class ReleaseOrderReqVO(OrderActionReqVO):
    reason: Text256 = Field(description="解除订单领取的原因")


class ShipOrderReqVO(OrderActionReqVO):
    carrier: Text64
    tracking_no: Text64


class CompleteOrderReqVO(OrderActionReqVO):
    delivery_ref: Text64
    delivery_note: Text256


class ApplyRefundReqVO(WireVO):
    order_id: Id
    version: Version
    apply_key: RequestKey
    reason: Text256


class RefundActionReqVO(IdReqVO):
    order_version: Version
    refund_version: Version


class ResumeRefundReqVO(RefundActionReqVO):
    pay_version: Version


class RetryRefundReqVO(ResumeRefundReqVO):
    pay_refund_version: Version


class ApproveRefundReqVO(ResumeRefundReqVO):
    decision: Literal["APPROVE"]
    review_note: Text256 | None
    reason_code: RefundReason
    evidence_ref: Text64 | None


class RejectRefundReqVO(RefundActionReqVO):
    decision: Literal["REJECT"]
    review_note: Text256


Review = Annotated[
    ApproveRefundReqVO | RejectRefundReqVO,
    Field(discriminator="decision"),
]


class ReviewRefundReqVO(RootModel[Review]):
    pass


# 先核原串精度，再交给公共范围类型收集两个同名参数并检查起止顺序。
TimeRange = Annotated[
    DateTimeRangeInput | None,
    BeforeValidator(
        TypeAdapter(tuple[Utc, Utc] | None).validate_python,
        json_schema_input_type=tuple[Utc, Utc] | None,
    ),
]


class PageReqVO(PageQuery, validate_by_name=False):
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    order_no: RequestKey | None = None


class MemberOrderPageReqVO(PageReqVO):
    state: OrderState | None = None


class AdminOrderPageReqVO(MemberOrderPageReqVO):
    member_id: Id | None = None
    pay_order_id: Id | None = None
    fulfillment_type: Fulfillment | None = None
    create_time: TimeRange = None


class RefundPageReqVO(PageReqVO):
    biz_refund_no: RequestKey | None = None
    state: RefundState | None = None
    create_time: TimeRange = None

from typing import Self

from pydantic import ConfigDict, StrictBool, model_validator

from module_pay.definitions.constants.pay_types import (
    AmountFen,
    Count,
    Currency,
    RequestKey,
    ShortNumber,
    Version,
)
from module_pay.definitions.enums.order_state_enum import OrderState as PayOrderState
from module_pay.definitions.enums.refund_reason_enum import RefundReason
from module_pay.definitions.enums.refund_state_enum import RefundState as PayRefundState
from module_trade.controller.vo.trade_field_vo import (
    Action,
    Actor,
    Fulfillment,
    Id,
    OrderState,
    Quantity,
    ReceiverVO,
    RefundState,
    Text64,
    Text128,
    Text256,
    Text512,
    Utc,
    WireVO,
)


class CreateOrderRespVO(WireVO):
    id: Id
    order_no: RequestKey
    version: Version
    pay_order_id: Id
    amount_fen: AmountFen
    currency: Currency
    expires_at: Utc
    state: OrderState


class OrderSummaryVO(CreateOrderRespVO):
    product_name: Text128
    spec_text: Text512 | None
    fulfillment_type: Fulfillment
    quantity: Quantity
    unit_price_fen: AmountFen
    create_time: Utc
    pay_state: PayOrderState
    review_required: StrictBool
    refund_state: RefundState | None

    @model_validator(mode="after")
    def check_snapshot(self) -> Self:
        if self.amount_fen != self.quantity * self.unit_price_fen:
            raise ValueError("amount")
        manual = self.fulfillment_type == "MANUAL"
        if manual and (self.quantity != 1 or self.state == "SHIPPED"):
            raise ValueError("manual")
        return self


class AdminOrderSummaryVO(OrderSummaryVO):
    member_id: Id
    member_nickname: str | None
    claimed_by: Id | None
    claimed_by_name: str | None


class MemberOrderPageRespVO(WireVO):
    items: list[OrderSummaryVO]
    total: Count


class AdminOrderPageRespVO(WireVO):
    items: list[AdminOrderSummaryVO]
    total: Count


class ApplyRefundRespVO(WireVO):
    id: Id
    state: RefundState
    refund_version: Version
    order_version: Version


class MemberRefundVO(WireVO):
    model_config = ConfigDict(
        json_schema_extra={
            "if": {"properties": {"state": {"const": "REJECTED"}}},
            "then": {"properties": {"reviewNote": {"type": "string"}}},
            "else": {"properties": {"reviewNote": {"type": "null"}}},
        }
    )
    id: Id
    biz_refund_no: RequestKey
    state: RefundState
    reason: Text256
    amount_fen: AmountFen
    create_time: Utc
    reviewed_at: Utc | None
    review_note: Text256 | None
    pay_refund_state: PayRefundState | None
    refunded_at: Utc | None

    @model_validator(mode="after")
    def only_rejection_is_public(self) -> Self:
        if (self.state == "REJECTED") != (self.review_note is not None):
            raise ValueError("reviewNote")
        return self


class DeliveryVO(WireVO):
    delivery_target: Text128 | None
    receiver: ReceiverVO | None
    carrier: Text64 | None
    tracking_no: Text64 | None
    shipped_at: Utc | None
    auto_receive_at: Utc | None
    delivery_note: Text256 | None
    completed_at: Utc | None
    cancelled_at: Utc | None
    paid_at: Utc | None
    pay_version: Version
    can_cancel: StrictBool


class MemberOrderDetailRespVO(OrderSummaryVO, DeliveryVO):
    refunds: list[MemberRefundVO]
    can_pay: StrictBool
    can_receive: StrictBool
    can_apply_refund: StrictBool


class OrderLogVO(WireVO):
    order_version: Version
    action: Action
    from_state: OrderState | None
    to_state: OrderState
    actor_type: Actor
    actor_id: Id | None
    actor_name: str | None
    refund_id: Id | None
    event_no: ShortNumber | None
    occurred_at: Utc
    reason: Text256 | None


class AdminOrderDetailRespVO(AdminOrderSummaryVO, DeliveryVO):
    spu_id: Id
    sku_id: Id
    claimed_at: Utc | None
    delivery_ref: Text64 | None
    timeline: list[OrderLogVO]
    can_claim: StrictBool
    can_release: StrictBool
    can_ship: StrictBool
    can_complete: StrictBool


class RefundSummaryVO(ApplyRefundRespVO):
    biz_refund_no: RequestKey
    order_id: Id
    order_no: RequestKey
    order_state: OrderState
    member_id: Id
    member_nickname: str | None
    amount_fen: AmountFen
    currency: Currency
    create_time: Utc
    pay_state: PayOrderState
    review_required: StrictBool
    pay_refund_state: PayRefundState | None


class RefundPageRespVO(WireVO):
    items: list[RefundSummaryVO]
    total: Count


class RefundDetailRespVO(RefundSummaryVO):
    reason: Text256
    fulfillment_type: Fulfillment
    carrier: Text64 | None
    tracking_no: Text64 | None
    delivery_ref: Text64 | None
    completed_at: Utc | None
    pay_order_id: Id
    pay_version: Version
    paid_at: Utc
    pay_refund_id: Id | None
    pay_refund_version: Version | None
    reviewer_id: Id | None
    reviewed_at: Utc | None
    review_note: Text256 | None
    evidence_ref: Text64 | None
    reason_code: RefundReason | None
    refunded_at: Utc | None
    can_approve: StrictBool
    can_reject: StrictBool
    can_resume: StrictBool
    can_retry: StrictBool

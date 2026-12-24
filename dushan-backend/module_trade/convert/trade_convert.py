"""仅从交易快照和复核后的支付事实构造合同字段，禁止透传 ORM 行。"""

from datetime import datetime

from module_pay.api.refund.dto.pay_refund_resp_dto import PayRefundRespDTO
from module_trade.controller.vo.trade_field_vo import ReceiverVO
from module_trade.controller.vo.trade_resp_vo import (
    AdminOrderDetailRespVO,
    AdminOrderSummaryVO,
    CreateOrderRespVO,
    DeliveryVO,
    MemberOrderDetailRespVO,
    MemberRefundVO,
    OrderLogVO,
    OrderSummaryVO,
    RefundDetailRespVO,
    RefundSummaryVO,
)
from module_trade.dal.dataobject.trade_order_do import TradeOrderDO
from module_trade.dal.dataobject.trade_order_log_do import TradeOrderLogDO
from module_trade.dal.dataobject.trade_refund_do import TradeRefundDO
from module_trade.definitions.constants.trade_permission_constants import TradePermissions as Perm
from module_trade.service.bo.trade_state_bo import (
    REFUNDABLE,
    Operator,
    TradeState,
    can_release,
    fulfillment_permission,
)


def _id(value: int | None) -> str | None:
    return None if value is None else str(value)


def _time(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat(timespec="seconds")


def created(row: TradeOrderDO) -> CreateOrderRespVO:
    return CreateOrderRespVO(
        id=str(row.id),
        orderNo=row.order_no,
        version=row.version,
        payOrderId=str(row.pay_order_id),
        amountFen=row.amount_fen,
        currency=row.currency,
        expiresAt=_time(row.expires_at),
        state=row.state,
    )


def order_summary(state: TradeState) -> OrderSummaryVO:
    row = state.order
    return OrderSummaryVO(
        **created(row).model_dump(),
        productName=row.product_name,
        specText=row.spec_text,
        fulfillmentType=row.fulfillment_type,
        quantity=row.quantity,
        unitPriceFen=row.unit_price_fen,
        createTime=_time(row.create_time),
        payState=state.payment.state,
        reviewRequired=state.payment.review_required,
        refundState=state.latest,
    )


def admin_summary(
    state: TradeState, members: dict[int, str | None], staff: dict[int, str]
) -> AdminOrderSummaryVO:
    return AdminOrderSummaryVO(
        **order_summary(state).model_dump(),
        memberId=str(state.order.member_id),
        memberNickname=members.get(state.order.member_id),
        claimedBy=_id(state.order.claimed_by),
        claimedByName=staff.get(state.order.claimed_by)
        if state.order.claimed_by is not None
        else None,
    )


def _delivery(
    state: TradeState, *, visible: bool, can_cancel: bool, auto_receive_at: datetime | None
) -> DeliveryVO:
    row = state.order
    receiver = None
    if visible and row.fulfillment_type == "EXPRESS":
        receiver = ReceiverVO(
            name=row.receiver_name, mobile=row.receiver_mobile, fullAddress=row.receiver_address
        )
    return DeliveryVO(
        deliveryTarget=row.delivery_target if visible else None,
        receiver=receiver,
        carrier=row.carrier,
        trackingNo=row.tracking_no,
        shippedAt=_time(row.shipped_at),
        autoReceiveAt=_time(auto_receive_at),
        deliveryNote=row.delivery_note,
        completedAt=_time(row.completed_at),
        cancelledAt=_time(row.cancelled_at),
        paidAt=_time(row.paid_at),
        payVersion=state.payment.version,
        canCancel=can_cancel,
    )


def member_refund(row: TradeRefundDO, payment: PayRefundRespDTO | None) -> MemberRefundVO:
    return MemberRefundVO(
        id=str(row.id),
        bizRefundNo=row.biz_refund_no,
        state=row.state,
        reason=row.request_reason,
        amountFen=row.amount_fen,
        createTime=_time(row.create_time),
        reviewedAt=_time(row.reviewed_at),
        reviewNote=row.review_note if row.state == "REJECTED" else None,
        payRefundState=payment.state if payment is not None else None,
        refundedAt=_time(row.refunded_at),
    )


def member_detail(
    state: TradeState,
    refunds: list[MemberRefundVO],
    now: datetime,
    *,
    auto_receive_at: datetime | None,
    can_apply_refund: bool,
) -> MemberOrderDetailRespVO:
    row = state.order
    return MemberOrderDetailRespVO(
        **order_summary(state).model_dump(),
        **_delivery(
            state, visible=True, can_cancel=state.can_close, auto_receive_at=auto_receive_at
        ).model_dump(),
        refunds=refunds,
        canPay=state.can_close and now < row.expires_at,
        canReceive=state.unfrozen and row.state == "SHIPPED" and row.fulfillment_type == "EXPRESS",
        canApplyRefund=can_apply_refund,
    )


def _log(row: TradeOrderLogDO, members: dict[int, str | None], staff: dict[int, str]) -> OrderLogVO:
    # 定时作业和支付通知没有个人操作人。
    actor_name = None
    if row.actor_type == "MEMBER":
        actor_name = members.get(row.actor_id)
    elif row.actor_type == "ADMIN":
        actor_name = staff.get(row.actor_id)
    return OrderLogVO(
        orderVersion=row.order_version,
        action=row.action,
        fromState=row.from_state,
        toState=row.to_state,
        actorType=row.actor_type,
        actorId=_id(row.actor_id),
        actorName=actor_name,
        refundId=_id(row.refund_id),
        eventNo=row.event_no,
        occurredAt=_time(row.occurred_at),
        reason=None if row.action == "APPROVE" else row.reason,
    )


def admin_detail(
    state: TradeState,
    operator: Operator,
    timeline: list[TradeOrderLogDO],
    members: dict[int, str | None],
    staff: dict[int, str],
    *,
    auto_receive_at: datetime | None,
) -> AdminOrderDetailRespVO:
    row = state.order
    grants = operator.permissions
    can_fulfill = fulfillment_permission(row) in grants
    claimed = row.state == "FULFILLING" and operator.identifier == row.claimed_by
    register = state.unfrozen and claimed and can_fulfill
    delivery = _delivery(
        state,
        visible=claimed and can_fulfill,
        auto_receive_at=auto_receive_at,
        can_cancel=state.can_close and set(Perm.CANCEL) <= grants,
    )
    return AdminOrderDetailRespVO(
        **admin_summary(state, members, staff).model_dump(),
        **delivery.model_dump(),
        spuId=str(row.spu_id),
        skuId=str(row.sku_id),
        claimedAt=_time(row.claimed_at),
        deliveryRef=row.delivery_ref,
        timeline=[_log(item, members, staff) for item in timeline],
        canClaim=state.unfrozen
        and row.state == "TO_FULFILL"
        and can_fulfill
        and Perm.ORDER_CLAIM in grants,
        canRelease=state.unfrozen and can_release(row, operator),
        canShip=register and row.fulfillment_type == "EXPRESS",
        canComplete=register and row.fulfillment_type == "MANUAL",
    )


def refund_summary(
    state: TradeState, row: TradeRefundDO, payment: PayRefundRespDTO | None, nickname: str | None
) -> RefundSummaryVO:
    order = state.order
    return RefundSummaryVO(
        id=str(row.id),
        state=row.state,
        refundVersion=row.version,
        orderVersion=order.version,
        bizRefundNo=row.biz_refund_no,
        orderId=str(order.id),
        orderNo=order.order_no,
        orderState=order.state,
        memberId=str(order.member_id),
        memberNickname=nickname,
        amountFen=row.amount_fen,
        currency=order.currency,
        createTime=_time(row.create_time),
        payState=state.payment.state,
        reviewRequired=state.payment.review_required,
        payRefundState=payment.state if payment is not None else None,
    )


def refund_detail(
    state: TradeState,
    row: TradeRefundDO,
    payment: PayRefundRespDTO | None,
    permissions: frozenset[str],
    nickname: str | None,
) -> RefundDetailRespVO:
    order = state.order
    eligible = state.paid and order.state in REFUNDABLE
    review = eligible and row.state == "REQUESTED"
    payout = eligible and set(Perm.PAYOUT) <= permissions
    approved = payout and row.state == "APPROVED"
    return RefundDetailRespVO(
        **refund_summary(state, row, payment, nickname).model_dump(),
        reason=row.request_reason,
        fulfillmentType=order.fulfillment_type,
        carrier=order.carrier,
        trackingNo=order.tracking_no,
        deliveryRef=order.delivery_ref,
        completedAt=_time(order.completed_at),
        payOrderId=str(order.pay_order_id),
        payVersion=state.payment.version,
        paidAt=_time(order.paid_at),
        payRefundId=str(payment.id) if payment is not None else None,
        payRefundVersion=payment.version if payment is not None else None,
        reviewerId=_id(row.reviewer_id),
        reviewedAt=_time(row.reviewed_at),
        reviewNote=row.review_note,
        evidenceRef=row.evidence_ref,
        reasonCode=row.reason_code,
        refundedAt=_time(row.refunded_at),
        canApprove=review and payout,
        canReject=review and set(Perm.REVIEW) <= permissions,
        canResume=approved
        and payment is None
        and row.approved_pay_version == state.payment.version,
        canRetry=approved
        and set(Perm.RETRY) <= permissions
        and payment is not None
        and payment.state == "FAILED",
    )

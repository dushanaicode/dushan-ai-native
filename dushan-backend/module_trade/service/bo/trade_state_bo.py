"""交易状态规则。调用者传入主库锁内已核对的事实，规则不获取锁、不写库。"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, NamedTuple

from framework.common.exception import ServiceException
from framework.starter_security.public import SecurityErrorCodes, SecurityException
from module_pay.api.order.dto.pay_order_resp_dto import PayOrderRespDTO
from module_pay.api.refund.dto.pay_refund_resp_dto import PayRefundRespDTO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as PayErrors
from module_pay.definitions.constants.pay_types import AmountFen, Currency, Identifier, RequestKey
from module_pay.definitions.enums.order_state_enum import OrderState as PayState
from module_pay.definitions.enums.refund_reason_enum import RefundReason
from module_pay.spi.notice.pay_event import PayEvent
from module_trade.controller.vo.trade_field_vo import Actor, OrderState, RefundState
from module_trade.controller.vo.trade_req_vo import (
    ApplyRefundReqVO,
    ApproveRefundReqVO,
    CancelOrderReqVO,
    CompleteOrderReqVO,
    CreateOrderReqVO,
    OrderActionReqVO,
    RefundActionReqVO,
    RejectRefundReqVO,
    ReleaseOrderReqVO,
    ResumeRefundReqVO,
    RetryRefundReqVO,
    ShipOrderReqVO,
)
from module_trade.dal.dataobject.trade_order_do import TradeOrderDO
from module_trade.dal.dataobject.trade_order_log_do import TradeOrderLogDO
from module_trade.dal.dataobject.trade_refund_do import TradeRefundDO
from module_trade.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_trade.definitions.constants.trade_job_constants import (
    ORDER_RECEIVE,
    ORDER_RECONCILE,
)
from module_trade.definitions.constants.trade_permission_constants import TradePermissions as Perm
from module_trade.util.trade_fact_utils import (
    approval_matches,
    check_application,
    check_event,
    check_purchase,
    check_refund,
)


class OrderStep(NamedTuple):
    state: OrderState
    stock: Literal["reserve", "consume", "release"] | None


def order_step(state: OrderState | None, action: str, actor: Actor) -> OrderStep:
    match state, action, actor:
        case None, "CREATE", "MEMBER":
            return OrderStep("WAIT_PAY", "reserve")
        case "WAIT_PAY", "CANCEL", "MEMBER" | "ADMIN" | "JOB":
            return OrderStep("CANCELLED", "release")
        case "WAIT_PAY", "PAID", "PAY_NOTICE":
            return OrderStep("TO_FULFILL", None)
        case "TO_FULFILL", "CLAIM", "ADMIN":
            return OrderStep("FULFILLING", None)
        case "FULFILLING", "RELEASE", "ADMIN":
            return OrderStep("TO_FULFILL", None)
        case "FULFILLING", "SHIP", "ADMIN":
            return OrderStep("SHIPPED", "consume")
        case "FULFILLING", "COMPLETE", "ADMIN":
            return OrderStep("COMPLETED", "consume")
        case ("SHIPPED", "RECEIVE", "MEMBER") | ("SHIPPED", "AUTO_RECEIVE", "JOB"):
            return OrderStep("COMPLETED", None)
        case "TO_FULFILL", "REFUNDED", "PAY_NOTICE":
            return OrderStep("REFUNDED", "release")
        case "SHIPPED" | "COMPLETED", "REFUNDED", "PAY_NOTICE":
            return OrderStep("REFUNDED", None)
        case _:
            raise ServiceException(Errors.ORDER_STATE_INVALID)


def refund_step(state: RefundState | None, action: str, actor: Actor) -> RefundState:
    match state, action, actor:
        case None, "APPLY", "MEMBER":
            return "REQUESTED"
        case "REQUESTED", "REJECT", "ADMIN":
            return "REJECTED"
        case "REQUESTED", "APPROVE", "ADMIN":
            return "APPROVED"
        case "APPROVED", "REFUNDED", "PAY_NOTICE":
            return "SUCCESS"
        case _:
            raise ServiceException(Errors.REFUND_STATE_INVALID)


def require_version(current: int, submitted: int) -> None:
    if current != submitted:
        raise ServiceException(Errors.VERSION_CONFLICT)


@dataclass(frozen=True)
class Operator:
    actor: Actor
    identifier: int | None
    permissions: frozenset[str]
    capability: str | None

    def require(self, order: TradeOrderDO, action: str) -> None:
        if self.actor == "MEMBER":
            if self.identifier != order.member_id:
                raise ServiceException(Errors.NOT_FOUND)
        elif self.actor == "ADMIN":
            if (
                self.identifier is None
                or not set(required_permissions(order, action)) <= self.permissions
            ):
                raise SecurityException(SecurityErrorCodes.DENIED)
        else:
            capability = {
                "CANCEL": ORDER_RECONCILE,
                "AUTO_RECEIVE": ORDER_RECEIVE,
                "PAID": "pay.notice.dispatch",
                "REFUNDED": "pay.notice.dispatch",
            }[action]
            if self.identifier is not None or self.capability != capability:
                raise SecurityException(SecurityErrorCodes.DENIED)


def create_step(
    operator: Operator,
    req: CreateOrderReqVO,
    *,
    existing: TradeOrderDO | None,
) -> OrderStep | None:
    """仅对已在锁内核实的新购买意图执行，重放先按原键和完整请求回读。"""
    step = order_step(None, "CREATE", operator.actor)
    if operator.identifier is None:
        raise SecurityException(SecurityErrorCodes.DENIED)
    if existing is not None:
        operator.require(existing, "CREATE")
        check_purchase(existing, req)
        return None
    # 新单的会员、渠道与库存资格由支付、商品 API 在同一写事务中核实。
    return step


def required_permissions(order: TradeOrderDO, action: str) -> tuple[str, ...]:
    match action:
        case "CLAIM":
            return (*Perm.ORDER_READ, Perm.ORDER_CLAIM, fulfillment_permission(order))
        case "RELEASE":
            return (*Perm.ORDER_READ, Perm.ORDER_RELEASE)
        case "SHIP":
            return (*Perm.ORDER_READ, Perm.ORDER_SHIP)
        case "COMPLETE":
            return (*Perm.ORDER_READ, Perm.ORDER_COMPLETE)
        case "CANCEL" | "REQUEST_CLOSE":
            return Perm.CANCEL
        case "REJECT":
            return Perm.REVIEW
        case "APPROVE" | "RESUME":
            return Perm.PAYOUT
        case "RETRY":
            return Perm.RETRY
        case _:
            raise SecurityException(SecurityErrorCodes.DENIED)


def fulfillment_permission(order: TradeOrderDO) -> str:
    return {"EXPRESS": Perm.ORDER_SHIP, "MANUAL": Perm.ORDER_COMPLETE}[order.fulfillment_type]


def fulfillment_action(req: OrderActionReqVO) -> str:
    return {
        OrderActionReqVO: "CLAIM",
        ReleaseOrderReqVO: "RELEASE",
        ShipOrderReqVO: "SHIP",
        CompleteOrderReqVO: "COMPLETE",
    }[type(req)]


def can_release(order: TradeOrderDO, operator: Operator) -> bool:
    # 系统登记是唯一交付事实。代解除与再次领取在同一事务中完成。
    return (
        order.state == "FULFILLING"
        and operator.actor == "ADMIN"
        and operator.identifier is not None
        and set(required_permissions(order, "RELEASE")) <= operator.permissions
        and (
            order.claimed_by == operator.identifier
            or {Perm.ORDER_HANDOVER, *required_permissions(order, "CLAIM")} <= operator.permissions
        )
    )


@dataclass(frozen=True)
class Payment:
    """已核对应用、业务号、会员、原额、币种及期限的主单事实。"""

    state: PayState
    version: int
    review_required: bool
    has_applied_receipt: bool
    paid_at: datetime | None
    closed_at: datetime | None

    @classmethod
    def from_order(cls, pay: PayOrderRespDTO) -> "Payment":
        return cls(
            pay.state,
            pay.version,
            pay.review_required,
            pay.has_applied_receipt,
            pay.paid_at,
            pay.closed_at,
        )


REFUNDABLE = ("TO_FULFILL", "SHIPPED", "COMPLETED")


def verify_refund_approval(
    order_id: Identifier,
    biz_no: RequestKey,
    member_id: Identifier,
    biz_refund_no: RequestKey,
    amount_fen: AmountFen,
    currency: Currency,
    reason_code: RefundReason,
    *,
    order: TradeOrderDO,
    refund: TradeRefundDO | None,
    approval: TradeOrderLogDO | None,
) -> None:
    """用支付提供的原始意图核交易侧审批。仅本边界返回支付错误码。"""
    if (
        order.state not in REFUNDABLE
        or order.paid_at is None
        or refund is None
        or refund.state != "APPROVED"
        or approval is None
    ):
        raise ServiceException(PayErrors.NOT_REFUNDABLE)
    if (
        order.pay_order_id != order_id
        or order.order_no != biz_no
        or order.member_id != member_id
        or refund.biz_refund_no != biz_refund_no
        or order.amount_fen != amount_fen
        or order.currency != currency
        or refund.reason_code != reason_code
        or not approval_matches(order, refund, approval)
    ):
        raise ServiceException(PayErrors.FACT_MISMATCH)


@dataclass(frozen=True)
class TradeState:
    order: TradeOrderDO
    payment: Payment
    latest: RefundState | None

    @property
    def paid(self) -> bool:
        pay = self.payment
        return (
            pay.state == "PAID"
            and pay.closed_at is None
            and pay.has_applied_receipt
            and not pay.review_required
            and self.order.paid_at is not None
            and self.order.paid_at == pay.paid_at
        )

    @property
    def can_close(self) -> bool:
        return (
            self.order.state == "WAIT_PAY"
            and self.payment.state == "OPEN"
            and self.payment.paid_at is None
            and self.payment.closed_at is None
            and not self.payment.has_applied_receipt
            and not self.payment.review_required
        )

    @property
    def unfrozen(self) -> bool:
        return self.paid and self.latest in (None, "REJECTED")

    def receive_deadline(self, auto_receive_days: int) -> datetime:
        """发货时间不变，在途订单按本次判断时的配置重算。"""
        return self.order.shipped_at + timedelta(days=auto_receive_days)

    def in_window(self, now: datetime, self_refund_days: int) -> bool:
        return self.order.state != "COMPLETED" or now < self.order.completed_at + timedelta(
            days=self_refund_days
        )

    @property
    def accepts_application(self) -> bool:
        return self.unfrozen and self.order.state in REFUNDABLE

    def require_paid(self) -> None:
        if self.payment.review_required:
            raise ServiceException(Errors.REVIEW_REQUIRED)
        if not self.paid:
            raise ServiceException(Errors.FACT_MISMATCH)

    def require_unfrozen(self) -> None:
        if self.latest in ("REQUESTED", "APPROVED"):
            raise ServiceException(Errors.REFUND_ACTIVE)
        if self.latest == "SUCCESS":
            raise ServiceException(Errors.REFUND_STATE_INVALID)
        self.require_paid()

    def _order_request(self, req: OrderActionReqVO) -> None:
        if int(req.id) != self.order.id:
            raise ServiceException(Errors.NOT_FOUND)
        require_version(self.order.version, req.version)

    def _refund_request(self, row: TradeRefundDO, req: RefundActionReqVO) -> None:
        if int(req.id) != row.id or row.order_id != self.order.id:
            raise ServiceException(Errors.NOT_FOUND)
        if row.amount_fen != self.order.amount_fen or row.state != self.latest:
            raise ServiceException(Errors.FACT_MISMATCH)
        require_version(self.order.version, req.order_version)
        require_version(row.version, req.refund_version)

    def fulfill(self, req: OrderActionReqVO, operator: Operator) -> OrderStep:
        order = self.order
        action = fulfillment_action(req)
        operator.require(order, action)
        self._order_request(req)
        step = order_step(order.state, action, operator.actor)
        self.require_unfrozen()
        if action == "RELEASE" and not can_release(order, operator):
            raise SecurityException(SecurityErrorCodes.DENIED)
        if isinstance(req, (ShipOrderReqVO, CompleteOrderReqVO)):
            if (action == "SHIP") != (order.fulfillment_type == "EXPRESS"):
                raise ServiceException(Errors.ORDER_STATE_INVALID)
            if order.claimed_by != operator.identifier:
                raise ServiceException(Errors.CLAIM_CONFLICT)
        return step

    def due_to_receive(self, now: datetime, days: int) -> bool:
        deadline = self.receive_deadline(days)
        cursor = self.order.next_check_at
        return (
            cursor is not None
            and deadline <= now
            and (cursor <= now or deadline < self.order.auto_receive_at)
        )

    def receive(
        self,
        operator: Operator,
        now: datetime,
        req: OrderActionReqVO | None,
        *,
        auto_receive_days: int,
    ) -> OrderStep:
        action = "AUTO_RECEIVE" if req is None else "RECEIVE"
        order = self.order
        step = order_step(order.state, action, operator.actor)
        operator.require(order, action)
        if req is not None:
            self._order_request(req)
        self.require_unfrozen()
        if order.fulfillment_type != "EXPRESS":
            raise ServiceException(Errors.ORDER_STATE_INVALID)
        if action == "AUTO_RECEIVE" and not self.due_to_receive(now, auto_receive_days):
            raise ServiceException(Errors.ORDER_STATE_INVALID)
        return step

    def request_close(self, operator: Operator, req: CancelOrderReqVO) -> None:
        if operator.actor not in ("MEMBER", "ADMIN") or not self.can_close:
            raise ServiceException(Errors.ORDER_STATE_INVALID)
        operator.require(self.order, "REQUEST_CLOSE")
        self._order_request(req)
        require_version(self.payment.version, req.pay_version)

    def cancel(self, operator: Operator) -> OrderStep:
        step = order_step(self.order.state, "CANCEL", operator.actor)
        operator.require(self.order, "CANCEL")
        pay = self.payment
        if pay.review_required:
            raise ServiceException(Errors.REVIEW_REQUIRED)
        if (
            pay.state != "CLOSED"
            or pay.has_applied_receipt
            or pay.paid_at is not None
            or pay.closed_at is None
        ):
            raise ServiceException(Errors.ORDER_STATE_INVALID)
        return step

    def apply(
        self,
        operator: Operator,
        now: datetime,
        req: ApplyRefundReqVO,
        *,
        self_refund_days: int | None,
        existing: tuple[TradeRefundDO, TradeOrderLogDO] | None,
    ) -> RefundState | None:
        step = refund_step(None, "APPLY", operator.actor)
        operator.require(self.order, "APPLY")
        if int(req.order_id) != self.order.id:
            raise ServiceException(Errors.NOT_FOUND)
        if existing is not None:
            check_application(self.order, *existing, req)
            return None
        require_version(self.order.version, req.version)
        if self.order.state not in REFUNDABLE:
            raise ServiceException(Errors.ORDER_STATE_INVALID)
        self.require_unfrozen()
        if self.order.state == "COMPLETED":
            if self_refund_days is None:
                raise ValueError("trade.self_refund_days")
            if not self.in_window(now, self_refund_days):
                raise ServiceException(Errors.REFUND_WINDOW_CLOSED)
        return step

    def review(
        self,
        operator: Operator,
        row: TradeRefundDO,
        req: ApproveRefundReqVO | RejectRefundReqVO,
        *,
        paid_notice_done: bool,
    ) -> RefundState:
        result = refund_step(self.latest, req.decision, operator.actor)
        operator.require(self.order, req.decision)
        self._refund_request(row, req)
        self.require_paid()
        if self.order.state not in REFUNDABLE:
            raise ServiceException(Errors.REFUND_STATE_INVALID)
        if isinstance(req, ApproveRefundReqVO):
            require_version(self.payment.version, req.pay_version)
            if not paid_notice_done:
                raise ServiceException(Errors.FACT_MISMATCH)
            if (self.order.state == "TO_FULFILL") != (req.evidence_ref is None):
                raise ServiceException(Errors.EVIDENCE_REQUIRED)
        return result

    def payout(
        self,
        operator: Operator,
        refund: TradeRefundDO,
        req: ResumeRefundReqVO,
        payment: PayRefundRespDTO | None,
        *,
        approval: TradeOrderLogDO | None,
    ) -> None:
        """无支付记录仅允许按原批准意图继续首次建退。重试要求原退款明确失败。"""
        action = "RETRY" if isinstance(req, RetryRefundReqVO) else "RESUME"
        if (
            operator.actor != "ADMIN"
            or self.latest != "APPROVED"
            or self.order.state not in REFUNDABLE
        ):
            raise ServiceException(Errors.REFUND_STATE_INVALID)
        operator.require(self.order, action)
        self._refund_request(refund, req)
        require_version(self.payment.version, req.pay_version)
        if approval is None or not approval_matches(self.order, refund, approval):
            raise ServiceException(Errors.FACT_MISMATCH)
        if payment is None:
            if isinstance(req, RetryRefundReqVO):
                raise ServiceException(Errors.RESULT_UNKNOWN)
            self.require_paid()
            require_version(self.payment.version, refund.approved_pay_version)
            return
        check_refund(self.order, refund, payment)
        if isinstance(req, RetryRefundReqVO):
            if payment.state != "FAILED":
                raise ServiceException(Errors.REFUND_STATE_INVALID)
            self.require_paid()
            require_version(payment.version, req.pay_refund_version)


def notice_step(
    order: TradeOrderDO,
    event: PayEvent,
    operator: Operator,
    refund: TradeRefundDO | None,
    *,
    paid_notice_done: bool,
    previous: TradeOrderLogDO | None,
) -> tuple[OrderStep, RefundState | None] | None:
    """派发方已核对原实收及渠道成功时间。重放只核对已提交事实，不再生成转换。"""
    if operator.actor != "PAY_NOTICE":
        raise SecurityException(SecurityErrorCodes.DENIED)
    operator.require(order, event.type)
    check_event(order, event, refund, previous)
    if previous is not None:
        # 重放按原日志的起点重演转换，不能拿当前订单状态替代原起点。
        try:
            expected = order_step(previous.from_state, previous.action, previous.actor_type)
        except ServiceException as exc:
            raise ServiceException(Errors.FACT_MISMATCH) from exc
        if expected.state != previous.to_state:
            raise ServiceException(Errors.FACT_MISMATCH)
        return None
    step = order_step(order.state, event.type, operator.actor)
    # 支付派发持有主单、实收和退款锁，已核金额、复核标志与事件时间。
    if event.type == "PAID":
        return step, None
    if not paid_notice_done or order.paid_at is None or refund.state != "APPROVED":
        raise ServiceException(Errors.FACT_MISMATCH)
    return step, refund_step(refund.state, "REFUNDED", operator.actor)

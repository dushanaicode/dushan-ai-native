import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from framework.common.exception import ServiceException
from framework.starter_security.public import SecurityException
from module_pay.api.refund.dto.pay_refund_resp_dto import PayRefundRespDTO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as PayErrors
from module_pay.definitions.enums.order_state_enum import OrderState as PayState
from module_pay.definitions.enums.refund_reason_enum import RefundReason
from module_pay.definitions.enums.refund_state_enum import RefundState as PayRefundState
from module_trade.controller.vo.trade_pay_event_vo import TradePayEvent
from module_trade.controller.vo.trade_req_vo import (
    ApplyRefundReqVO,
    ApproveRefundReqVO,
    CancelOrderReqVO,
    CompleteOrderReqVO,
    CreateOrderReqVO,
    OrderActionReqVO,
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
from module_trade.definitions.constants.trade_permission_constants import TradePermissions as Perm
from module_trade.service.bo.trade_state_bo import (
    Operator,
    Payment,
    TradeState,
    can_release,
    create_step,
    notice_step,
    order_step,
    refund_step,
    verify_refund_approval,
)

pytestmark = pytest.mark.unit


def read(name):
    return json.loads((Path(__file__).parent / "contracts" / f"{name}.json").read_text("utf-8"))


STATES = read("states")
EVENTS = [TradePayEvent.model_validate(row) for row in read("events")]
ACTIONS = sorted(
    {
        item["event"]
        for group in (
            STATES["order"]["transitions"],
            STATES["refund"]["transitions"],
            STATES["unchanged"],
        )
        for item in group
    }
)
PAID = EVENTS[0].occurred_at
NOW = PAID + timedelta(days=14)
MEMBER = Operator("MEMBER", EVENTS[0].member_id, frozenset(), None)
ADMIN = Operator(
    "ADMIN",
    810000000000000002,
    frozenset(
        {
            Perm.ORDER_CLAIM,
            Perm.ORDER_RELEASE,
            Perm.ORDER_SHIP,
            Perm.ORDER_HANDOVER,
            Perm.ORDER_COMPLETE,
            *Perm.CANCEL,
            *Perm.RETRY,
        }
    ),
    None,
)
JOB = Operator("JOB", None, frozenset(), "trade.order.receive")
NOTICE = Operator("PAY_NOTICE", None, frozenset(), "pay.notice.dispatch")
SHIP = ShipOrderReqVO(id="1", version=3, carrier="快递", trackingNo="T01")
COMPLETE = CompleteOrderReqVO(id="1", version=3, deliveryRef="A01", deliveryNote="已开通")
RELEASE = ReleaseOrderReqVO(id="1", version=3, reason="已停止且未交付")
RECEIVE = OrderActionReqVO(id="1", version=3)
APPLY = ApplyRefundReqVO(
    orderId="1", version=3, applyKey=EVENTS[1].biz_refund_no, reason="申请原路退回"
)
APPROVE = ApproveRefundReqVO(
    id="21",
    orderVersion=3,
    refundVersion=1,
    payVersion=4,
    decision="APPROVE",
    reviewNote=None,
    reasonCode="CUSTOMER_REQUEST",
    evidenceRef=None,
)
REJECT = RejectRefundReqVO(
    id="21", orderVersion=3, refundVersion=1, decision="REJECT", reviewNote="未验收"
)
RESUME = ResumeRefundReqVO(id="21", orderVersion=3, refundVersion=2, payVersion=4)
RETRY = RetryRefundReqVO(id="21", orderVersion=3, refundVersion=2, payVersion=4, payRefundVersion=5)


def snapshot(state, latest=None, fulfillment="EXPRESS"):
    paid = state not in ("WAIT_PAY", "CANCELLED")
    order = TradeOrderDO(
        id=1,
        state=state,
        order_no=EVENTS[0].biz_no,
        pay_order_id=EVENTS[0].order_id,
        member_id=MEMBER.identifier,
        version=3,
        amount_fen=2500,
        currency="CNY",
        fulfillment_type=fulfillment,
        paid_at=PAID if paid else None,
        claimed_by=ADMIN.identifier if state == "FULFILLING" else None,
        completed_at=PAID if state == "COMPLETED" else None,
        shipped_at=PAID if state == "SHIPPED" else None,
        auto_receive_at=NOW,
        next_check_at=NOW,
        expires_at=NOW,
    )
    return TradeState(
        order,
        Payment(PayState.PAID if paid else PayState.OPEN, 4, False, paid, order.paid_at, None),
        latest,
    )


def application(state):
    return TradeRefundDO(
        id=21,
        order_id=1,
        biz_refund_no=APPLY.apply_key,
        state=state,
        amount_fen=2500,
        version=1 if state == "REQUESTED" else 2,
        approved_pay_version=4,
        reason_code="CUSTOMER_REQUEST",
    )


def payment(state):
    return PayRefundRespDTO(
        id=EVENTS[1].refund_id,
        order_id=EVENTS[0].order_id,
        biz_refund_no=APPLY.apply_key,
        amount_fen=2500,
        currency="CNY",
        reason_code="CUSTOMER_REQUEST",
        state=state,
        refunded_at=EVENTS[1].occurred_at if state == "SUCCESS" else None,
        version=5,
    )


@pytest.mark.parametrize(
    "domain,source",
    [(key, s) for key in ("order", "refund") for s in (None, *STATES[key]["states"])],
)
@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("actor", STATES["ActorType"])
def test_transition_matrix(domain, source, action, actor):
    expected = [
        t
        for t in STATES[domain]["transitions"]
        if t["from"] == source and t["event"] == action and actor in t["actors"]
    ]
    step = order_step if domain == "order" else refund_step
    if not expected:
        with pytest.raises(ServiceException) as error:
            step(source, action, actor)
        assert error.value.error_code == (
            Errors.ORDER_STATE_INVALID if domain == "order" else Errors.REFUND_STATE_INVALID
        )
        return
    (transition,) = expected
    result = step(source, action, actor)
    if domain == "order":
        assert result == (transition["to"], transition["stock"])
    else:
        assert result == transition["to"] and transition["stock"] is None


def test_only_new_available_purchase_can_reserve():
    req = CreateOrderReqVO.model_validate(read("member")[0]["request"])
    assert create_step(MEMBER, req, existing=None) == ("WAIT_PAY", "reserve")
    with pytest.raises(SecurityException):
        create_step(replace(MEMBER, identifier=None), req, existing=None)


@pytest.mark.parametrize("actor", [MEMBER, ADMIN])
def test_request_close_only_open_never_releases(actor):
    state = snapshot("WAIT_PAY")
    req = CancelOrderReqVO(id="1", version=3, payVersion=4)
    assert state.request_close(actor, req) is None
    for status in PayState:
        current = replace(state, payment=replace(state.payment, state=status, closed_at=NOW))
        if status != "OPEN":
            with pytest.raises(ServiceException):
                current.request_close(actor, req)
        if status == "CLOSED":
            assert current.cancel(actor) == ("CANCELLED", "release")
            for changed in (
                dict(has_applied_receipt=True),
                dict(review_required=True),
                dict(closed_at=None),
                dict(paid_at=PAID),
            ):
                with pytest.raises(ServiceException):
                    replace(current, payment=replace(current.payment, **changed)).cancel(actor)
        else:
            with pytest.raises(ServiceException):
                current.cancel(actor)
    assert state.order.state == "WAIT_PAY"


@pytest.mark.parametrize("latest", ["REQUESTED", "APPROVED", "SUCCESS"])
def test_refund_blocks_fulfillment_and_second_application(latest):
    for order, req in [
        ("TO_FULFILL", RECEIVE),
        ("FULFILLING", SHIP),
        ("FULFILLING", COMPLETE),
        ("FULFILLING", RELEASE),
    ]:
        state = snapshot(order, latest, "MANUAL" if req is COMPLETE else "EXPRESS")
        with pytest.raises(ServiceException):
            state.fulfill(req, ADMIN)
    state = snapshot("SHIPPED", latest)
    for actor, req in [(JOB, None), (MEMBER, RECEIVE)]:
        with pytest.raises(ServiceException):
            state.receive(actor, NOW, req, auto_receive_days=14)
    with pytest.raises(ServiceException):
        state.apply(MEMBER, NOW, APPLY, self_refund_days=7, existing=None)


@pytest.mark.parametrize(
    "patch",
    [
        dict(review_required=True),
        dict(has_applied_receipt=False),
        dict(state=PayState.REFUNDING),
        dict(paid_at=None),
        dict(paid_at=NOW),
        dict(closed_at=NOW),
    ],
)
def test_unconfirmed_or_frozen_funds(patch):
    state = snapshot("TO_FULFILL")
    blocked = replace(state, payment=replace(state.payment, **patch))
    assert not blocked.accepts_application
    with pytest.raises(ServiceException):
        blocked.fulfill(RECEIVE, ADMIN)
    with pytest.raises(ServiceException):
        blocked.apply(MEMBER, NOW, APPLY, self_refund_days=7, existing=None)
    with pytest.raises(ServiceException):
        replace(blocked, latest="REQUESTED").review(
            ADMIN, application("REQUESTED"), APPROVE, paid_notice_done=True
        )


@pytest.mark.parametrize("case", read("edges")["releaseChecks"], ids=lambda r: r["case"])
def test_release_check_and_action_agree(case):
    state = snapshot("FULFILLING")
    permissions = (
        ADMIN.permissions
        if case["hasHandoverPermission"]
        else ADMIN.permissions - {Perm.ORDER_HANDOVER}
    )
    actor = replace(ADMIN, identifier=int(case["operatorId"]), permissions=permissions)
    if case["registered"]:
        state.order.state = "SHIPPED" if "发货" in case["case"] else "COMPLETED"
    assert can_release(state.order, actor) == case["canRelease"]
    if case["canRelease"]:
        assert state.fulfill(RELEASE, actor) == ("TO_FULFILL", None)
    else:
        with pytest.raises(ServiceException if case["registered"] else SecurityException):
            state.fulfill(RELEASE, actor)


@pytest.mark.parametrize(
    "mode,req,other,target,grant",
    [
        ("EXPRESS", SHIP, COMPLETE, "SHIPPED", Perm.ORDER_SHIP),
        ("MANUAL", COMPLETE, SHIP, "COMPLETED", Perm.ORDER_COMPLETE),
    ],
)
def test_only_current_claimant_can_register_delivery(mode, req, other, target, grant):
    before = snapshot("TO_FULFILL", "REJECTED", mode)
    assert before.fulfill(RECEIVE, ADMIN) == ("FULFILLING", None)
    with pytest.raises(SecurityException):
        before.fulfill(RECEIVE, replace(ADMIN, permissions=ADMIN.permissions - {grant}))
    state = snapshot("FULFILLING", None, mode)
    assert state.fulfill(req, ADMIN) == (target, "consume")
    with pytest.raises(ServiceException):
        state.fulfill(other, ADMIN)
    substitute = replace(ADMIN, identifier=42)
    with pytest.raises(ServiceException) as exc:
        state.fulfill(req, substitute)
    assert exc.value.error_code == Errors.CLAIM_CONFLICT
    for required in (grant, Perm.ORDER_CLAIM, Perm.ORDER_HANDOVER):
        with pytest.raises(SecurityException):
            state.fulfill(RELEASE, replace(substitute, permissions=ADMIN.permissions - {required}))


def test_receive_requires_both_deadlines_job_or_owner():
    state = snapshot("SHIPPED", "REJECTED")
    assert state.receive(JOB, NOW, None, auto_receive_days=14) == ("COMPLETED", None)
    assert state.receive(MEMBER, PAID, RECEIVE, auto_receive_days=14) == ("COMPLETED", None)
    with pytest.raises(SecurityException):
        state.receive(
            replace(JOB, capability="trade.order.reconcile"), NOW, None, auto_receive_days=14
        )
    with pytest.raises(ServiceException):
        state.receive(replace(MEMBER, identifier=2), NOW, RECEIVE, auto_receive_days=14)
    for cursor in (None, NOW + timedelta(seconds=1)):
        state.order.next_check_at = cursor
        with pytest.raises(ServiceException):
            state.receive(JOB, NOW, None, auto_receive_days=14)


def test_current_days_override_saved_deadlines_without_changing_the_order():
    state = snapshot("SHIPPED")
    early = PAID + timedelta(days=1)
    state.order.next_check_at = early
    assert state.receive(JOB, early, None, auto_receive_days=1) == ("COMPLETED", None)
    with pytest.raises(ServiceException):
        state.receive(JOB, NOW, None, auto_receive_days=90)
    assert state.order.auto_receive_at == NOW
    completed = snapshot("COMPLETED")
    assert completed.in_window(NOW, self_refund_days=15)
    assert not completed.in_window(NOW, self_refund_days=14)
    assert completed.apply(MEMBER, NOW, APPLY, self_refund_days=15, existing=None) == "REQUESTED"
    with pytest.raises(ServiceException) as error:
        completed.apply(MEMBER, NOW, APPLY, self_refund_days=14, existing=None)
    assert error.value.error_code == Errors.REFUND_WINDOW_CLOSED


@pytest.mark.parametrize(
    ("order", "latest", "payment", "error"),
    [
        ("WAIT_PAY", None, "OPEN", Errors.ORDER_STATE_INVALID),
        ("TO_FULFILL", "REQUESTED", "PAID", Errors.REFUND_ACTIVE),
        ("TO_FULFILL", "APPROVED", "REFUNDING", Errors.REFUND_ACTIVE),
        ("TO_FULFILL", None, "OPEN", Errors.FACT_MISMATCH),
    ],
)
def test_application_distinguishes_state_active_refund_and_inconsistent_receipt(
    order, latest, payment, error
):
    state = snapshot(order, latest)
    state = replace(state, payment=replace(state.payment, state=PayState(payment)))
    with pytest.raises(ServiceException) as exc:
        state.apply(MEMBER, NOW, APPLY, self_refund_days=7, existing=None)
    assert exc.value.error_code == error


def test_apply_uses_new_key_owner_version_and_completion_window():
    for source in ("WAIT_PAY", "FULFILLING", "CANCELLED", "REFUNDED"):
        with pytest.raises(ServiceException):
            snapshot(source).apply(MEMBER, PAID, APPLY, self_refund_days=7, existing=None)
    for source in ("TO_FULFILL", "SHIPPED"):
        assert (
            snapshot(source).apply(MEMBER, NOW, APPLY, self_refund_days=7, existing=None)
            == "REQUESTED"
        )
    state = snapshot("COMPLETED", "REJECTED")
    limit = PAID + timedelta(days=7)
    assert (
        state.apply(MEMBER, limit - timedelta(seconds=1), APPLY, self_refund_days=7, existing=None)
        == "REQUESTED"
    )
    for actor, now, req in [
        (MEMBER, limit, APPLY),
        (MEMBER, NOW, APPLY),
        (replace(MEMBER, identifier=42), PAID, APPLY),
        (MEMBER, PAID, APPLY.model_copy(update={"version": 2})),
    ]:
        with pytest.raises(ServiceException):
            state.apply(actor, now, req, self_refund_days=7, existing=None)


@pytest.mark.parametrize(
    "source,mode,proof",
    [
        ("TO_FULFILL", "EXPRESS", None),
        ("SHIPPED", "EXPRESS", "RETURN1"),
        ("COMPLETED", "MANUAL", "REVOKE1"),
        ("COMPLETED", "EXPRESS", "RETURN2"),
    ],
)
def test_approval_requires_original_facts_and_authority(source, mode, proof):
    state = snapshot(source, "REQUESTED", mode)
    row = application("REQUESTED")
    req = APPROVE.model_copy(update={"evidence_ref": proof})
    assert state.review(ADMIN, row, req, paid_notice_done=True) == "APPROVED"
    reviewer = replace(ADMIN, permissions=frozenset(Perm.REVIEW))
    assert state.review(reviewer, row, REJECT, paid_notice_done=True) == "REJECTED"
    for permission in Perm.PAYOUT:
        with pytest.raises(SecurityException):
            state.review(
                replace(ADMIN, permissions=ADMIN.permissions - {permission}),
                row,
                req,
                paid_notice_done=True,
            )
    for patch in (
        {"evidence_ref": None if proof else "unexpected"},
        {"order_version": 7},
        {"refund_version": 3},
        {"pay_version": 8},
    ):
        with pytest.raises(ServiceException):
            state.review(ADMIN, row, req.model_copy(update=patch), paid_notice_done=True)
    with pytest.raises(ServiceException):
        state.review(ADMIN, row, req, paid_notice_done=False)
    assert row.state == "REQUESTED" and state.order.state == source


@pytest.mark.parametrize("case", read("edges")["invalidRefundApprovals"])
def test_pre_send_check_uses_approved_intent_and_original_evidence(case):
    source = next(
        entry["response"]["data"]
        for entry in read("edges")["valid"]
        if entry["path"].endswith("/refund/get") and entry["response"]["data"]["canResume"]
    )
    order = snapshot(source["orderState"], "APPROVED").order
    order.id = int(source["orderId"])
    order.version = source["orderVersion"]
    approval = TradeOrderLogDO(
        order_id=order.id,
        order_version=order.version,
        action="APPROVE",
        from_state=order.state,
        to_state=order.state,
        actor_type="ADMIN",
        actor_id=int(source["reviewerId"]),
        refund_id=int(source["id"]),
        reason=source["evidenceRef"],
    )

    def verify(row):
        order.pay_order_id = int(row["payOrderId"])
        order.currency = row["currency"]
        refund = TradeRefundDO(
            id=int(row["id"]),
            order_id=int(row["orderId"]),
            state=row["state"],
            biz_refund_no=row["bizRefundNo"],
            amount_fen=row["amountFen"],
            reviewer_id=int(row["reviewerId"]),
            evidence_ref=row["evidenceRef"],
            reason_code=row["reasonCode"],
        )
        return verify_refund_approval(
            int(source["payOrderId"]),
            source["orderNo"],
            int(source["memberId"]),
            source["bizRefundNo"],
            source["amountFen"],
            source["currency"],
            RefundReason(source["reasonCode"]),
            order=order,
            refund=refund,
            approval=approval,
        )

    assert verify(source) is None
    with pytest.raises(ServiceException) as error:
        verify(source | case["change"])
    assert error.value.error_code == vars(PayErrors)[case["error"]]


def test_payout_recovery_does_not_resend_unknown_or_unconfirmed():
    state = snapshot("SHIPPED", "APPROVED")
    row = application("APPROVED")
    row.reviewer_id = ADMIN.identifier
    row.evidence_ref = "RETURN1"
    approval = TradeOrderLogDO(
        action="APPROVE",
        order_version=state.order.version,
        actor_type="ADMIN",
        actor_id=ADMIN.identifier,
        order_id=1,
        refund_id=21,
        from_state="SHIPPED",
        to_state="SHIPPED",
        reason="RETURN1",
    )
    with pytest.raises(ServiceException) as err:
        state.payout(ADMIN, row, RESUME, None, approval=None)
    assert err.value.error_code == Errors.FACT_MISMATCH
    assert state.payout(ADMIN, row, RESUME, None, approval=approval) is None
    with pytest.raises(ServiceException) as err:
        state.payout(ADMIN, row, RETRY, None, approval=approval)
    assert err.value.error_code == Errors.RESULT_UNKNOWN
    row.approved_pay_version = 3
    with pytest.raises(ServiceException) as err:
        state.payout(ADMIN, row, RESUME, None, approval=approval)
    assert err.value.error_code == Errors.VERSION_CONFLICT
    row.approved_pay_version = 4
    approval.reason = "WRONG"
    with pytest.raises(ServiceException):
        state.payout(ADMIN, row, RESUME, payment("FAILED"), approval=approval)
    approval.reason = row.evidence_ref
    for status in PayRefundState:
        pay = payment(status)
        assert state.payout(ADMIN, row, RESUME, pay, approval=approval) is None
        if status == "FAILED":
            assert state.payout(ADMIN, row, RETRY, pay, approval=approval) is None
            with pytest.raises(SecurityException):
                state.payout(
                    replace(ADMIN, permissions=frozenset(Perm.PAYOUT)),
                    row,
                    RETRY,
                    pay,
                    approval=approval,
                )
            for patch in ({"version": 6}, {"biz_refund_no": "C" * 32}, {"order_id": 1}):
                with pytest.raises(ServiceException):
                    state.payout(
                        ADMIN,
                        row,
                        RETRY,
                        pay.model_copy(update=patch),
                        approval=approval,
                    )
        else:
            with pytest.raises(ServiceException):
                state.payout(ADMIN, row, RETRY, pay, approval=approval)
    assert row.state == "APPROVED" and state.order.state == "SHIPPED"


def test_notice_order_and_refund_are_one_transition():
    state = snapshot("WAIT_PAY")
    state = replace(state, payment=Payment(PayState.PAID, 4, False, True, PAID, None))
    assert notice_step(
        state.order, EVENTS[0], NOTICE, None, previous=None, paid_notice_done=False
    ) == (
        ("TO_FULFILL", None),
        None,
    )
    for field, value in {
        "order_id": 3,
        "member_id": 5,
        "app_code": "DEMO",
        "biz_no": "C" * 32,
        "currency": "USD",
        "amount_fen": 1,
    }.items():
        with pytest.raises(ServiceException):
            notice_step(
                state.order,
                EVENTS[0].model_copy(update={field: value}),
                NOTICE,
                None,
                previous=None,
                paid_notice_done=False,
            )
    for source in ("TO_FULFILL", "SHIPPED", "COMPLETED"):
        state = snapshot(source, "APPROVED")
        state = replace(state, payment=replace(state.payment, state=PayState.REFUNDED))
        row = application("APPROVED")
        assert notice_step(
            state.order, EVENTS[1], NOTICE, row, previous=None, paid_notice_done=True
        ) == (
            ("REFUNDED", "release" if source == "TO_FULFILL" else None),
            "SUCCESS",
        )
        for ref, done in [(None, True), (row, False), (application("REQUESTED"), True)]:
            with pytest.raises(ServiceException):
                notice_step(
                    state.order, EVENTS[1], NOTICE, ref, previous=None, paid_notice_done=done
                )
        row.biz_refund_no = "F" * 32
        with pytest.raises(ServiceException):
            notice_step(state.order, EVENTS[1], NOTICE, row, previous=None, paid_notice_done=True)


def test_purchase_and_application_replays_match_only_immutable_original_fields():
    member = {s["path"]: s["request"] for s in read("member")}
    req = CreateOrderReqVO.model_validate(member["/app-api/trade/order/create"])
    order = TradeOrderDO(
        member_id=MEMBER.identifier,
        order_no=req.request_key,
        spu_id=int(req.spu_id),
        sku_id=int(req.sku_id),
        spu_version=req.spu_version,
        quantity=req.quantity,
        unit_price_fen=req.expected_unit_price_fen,
        fulfillment_type=req.fulfillment_type,
        receiver_name=req.receiver.name,
        receiver_mobile=req.receiver.mobile,
        receiver_address=req.receiver.full_address,
        state="REFUNDED",
    )
    facts = dict(existing=order)
    assert create_step(MEMBER, req, **facts) is None
    with pytest.raises(ServiceException) as mismatch:
        create_step(replace(MEMBER, identifier=99), req, **facts)
    assert mismatch.value.error_code == Errors.NOT_FOUND
    state = snapshot("REFUNDED", "SUCCESS")
    application_req = ApplyRefundReqVO.model_validate(member["/app-api/trade/refund/apply"])
    state.order.id = int(application_req.order_id)
    row = application("SUCCESS")
    row.order_id = state.order.id
    row.request_reason = application_req.reason
    log = TradeOrderLogDO(
        order_id=row.order_id,
        order_version=application_req.version + 1,
        action="APPLY",
        refund_id=row.id,
        actor_type="MEMBER",
        actor_id=MEMBER.identifier,
    )
    assert (
        state.apply(MEMBER, NOW, application_req, self_refund_days=7, existing=(row, log)) is None
    )
    for case in read("edges")["invalidReplays"]:
        with pytest.raises(ServiceException) as conflict:
            if case["path"].endswith("/create"):
                create_step(MEMBER, CreateOrderReqVO.model_validate(case["request"]), **facts)
            else:
                state.apply(
                    MEMBER,
                    NOW,
                    ApplyRefundReqVO.model_validate(case["request"]),
                    self_refund_days=7,
                    existing=(row, log),
                )
        assert conflict.value.error_code == Errors.KEY_CONFLICT
    log.order_version += 1
    with pytest.raises(ServiceException) as changed:
        state.apply(MEMBER, NOW, application_req, self_refund_days=7, existing=(row, log))
    assert changed.value.error_code == Errors.KEY_CONFLICT


@pytest.mark.parametrize("event", EVENTS)
def test_replayed_event_never_advances_again(event):
    state = snapshot("REFUNDED", "SUCCESS")
    row = application("SUCCESS")
    row.pay_refund_id = EVENTS[1].refund_id
    row.refunded_at = EVENTS[1].occurred_at
    log = TradeOrderLogDO(
        order_id=1,
        order_version=2 if event.type == "PAID" else state.order.version,
        from_state="WAIT_PAY" if event.type == "PAID" else "SHIPPED",
        to_state="TO_FULFILL" if event.type == "PAID" else "REFUNDED",
        actor_type="PAY_NOTICE",
        action=event.type,
        occurred_at=event.occurred_at,
        event_no=event.event_no,
        refund_id=21 if event.type == "REFUNDED" else None,
    )
    assert notice_step(state.order, event, NOTICE, row, paid_notice_done=True, previous=log) is None
    for field, value in [
        ("amount_fen", 100),
        ("event_no", "X"),
        ("occurred_at", NOW),
        ("order_id", 42),
    ]:
        with pytest.raises(ServiceException) as mismatch:
            notice_step(
                state.order,
                event.model_copy(update={field: value}),
                NOTICE,
                row,
                paid_notice_done=True,
                previous=log,
            )
        assert mismatch.value.error_code == Errors.FACT_MISMATCH
    for field, value in [
        ("from_state", "FULFILLING"),
        ("to_state", log.from_state),
        ("action", "CLAIM"),
        ("order_version", state.order.version + 1),
    ]:
        original = getattr(log, field)
        setattr(log, field, value)
        with pytest.raises(ServiceException) as mismatch:
            notice_step(state.order, event, NOTICE, row, paid_notice_done=True, previous=log)
        assert mismatch.value.error_code == Errors.FACT_MISMATCH
        setattr(log, field, original)
    if event.type == "REFUNDED":
        for source in ("TO_FULFILL", "SHIPPED", "COMPLETED"):
            log.from_state = source
            assert (
                notice_step(state.order, event, NOTICE, row, paid_notice_done=True, previous=log)
                is None
            )
        log.order_version -= 1
        with pytest.raises(ServiceException) as stale:
            notice_step(state.order, event, NOTICE, row, paid_notice_done=True, previous=log)
        assert stale.value.error_code == Errors.FACT_MISMATCH
        log.order_version += 1
        row.pay_refund_id += 1
        with pytest.raises(ServiceException):
            notice_step(state.order, event, NOTICE, row, paid_notice_done=True, previous=log)

from datetime import timedelta
from unittest.mock import AsyncMock

import pytest

from framework.common.exception import ServiceException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseException
from framework.starter_security.public import SecurityException
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors


async def test_consumer_write_and_log_roll_back_together(trade, monkeypatch):
    t = trade
    await t.waiting()
    await t.demo.mock_pay(t.mark)
    handle = t.handler.handle

    async def fail_after_write(event):
        await handle(event)
        assert (await t.ledger.demos.by_order(t.order)).paid
        raise RuntimeError("controlled")

    with monkeypatch.context() as m:
        m.setattr(t.handler, "handle", fail_after_write)
        await t.dispatch()
    notice = await t.ledger.notices.by_order_event(t.order, "PAID")
    assert notice.state == "RETRY" and notice.attempts == 1
    assert (await t.ledger.logs.by_attempt(notice.id, 1)).outcome == "rolled_back"
    demo = await t.demo.get(t.id)
    assert not demo.paid and demo.version == 1
    await t.notices.retry(PayVersionReqVO(id=str(notice.id), version=notice.version))
    assert await t.dispatch() == 1 and await t.dispatch() == 0
    demo = await t.demo.get(t.id)
    assert demo.paid and demo.version == 2
    assert (await t.ledger.logs.by_attempt(notice.id, 2)).outcome == "committed"
    done = await t.ledger.notices.by_id(notice.id)
    assert done.state == "DONE" and done.event_no == notice.event_no
    with pytest.raises(ServiceException) as exc:
        await t.notices.retry(PayVersionReqVO(id=str(done.id), version=done.version))
    assert exc.value.error_code == Errors.NOTICE_RETRY_DENIED


async def test_delivery_requires_capability_and_unexpired_lease(trade):
    t = trade
    await t.waiting()
    await t.demo.mock_pay(t.mark)
    ledger = t.ledger
    initial = await ledger.notices.by_order_event(t.order, "PAID")
    t.job.capabilities = {"pay.order.sync"}
    with pytest.raises(SecurityException):
        await t.notices.dispatch(initial)
    t.job.capabilities = {"pay.notice.dispatch"}
    claim = await t.notices._claim(initial)
    assert await t.notices._claim(initial) is None
    await t.update(ledger.notices, claim.id, lease_until=ledger.now() - timedelta(seconds=1))
    await t.dispatch()
    verified = await ledger.notices.by_id(claim.id)
    assert verified.state == "PENDING"
    assert (await ledger.logs.by_attempt(claim.id, 1)).outcome == "unknown"
    await t.notices._consume(claim)
    assert not (await t.demo.get(t.id)).paid
    await t.dispatch()
    assert (await t.demo.get(t.id)).version == 2
    assert (await ledger.notices.by_id(claim.id)).state == "DONE"


async def test_refund_never_consumed_before_payment_done(trade):
    t = trade
    body = await t.paid()
    await t.demo.refund(body)
    paid = await t.ledger.notices.by_order_event(t.order, "PAID")
    # 在领取退款前模拟读到尚未完成的上一事件。
    await t.update(t.ledger.notices, paid.id, state="RUNNING")
    await t.dispatch()
    refund = await t.ledger.notices.by_order_event(t.order, "REFUNDED")
    assert refund.state == "UNKNOWN" and refund.attempts == 0
    assert not (await t.demo.get(t.id)).refunded
    await t.update(t.ledger.notices, paid.id, state="DONE")
    await t.update(t.ledger.notices, refund.id, next_at=t.ledger.now())
    await t.dispatch()
    assert (await t.demo.get(t.id)).refunded


async def test_notice_exhausts_backoff_then_dead(trade, monkeypatch):
    t = trade
    await t.waiting()
    await t.demo.mock_pay(t.mark)
    clock = t.ledger.now()
    monkeypatch.setattr(t.ledger, "now", lambda: clock)
    monkeypatch.setattr(t.handler, "handle", AsyncMock(side_effect=TimeoutError))
    for delay in (1, 5, 15, 60, 360):
        assert await t.dispatch() == 1
        row = await t.ledger.notices.by_order_event(t.order, "PAID")
        assert row.state == "RETRY" and row.next_at == clock + timedelta(minutes=delay)
        clock = row.next_at
    assert await t.dispatch() == 1
    row = await t.ledger.notices.by_order_event(t.order, "PAID")
    assert row.state == "DEAD" and row.attempts == 6 and row.next_at is None
    assert await t.dispatch() == 0
    assert not (await t.demo.get(t.id)).paid
    await t.notices.retry(PayVersionReqVO(id=str(row.id), version=row.version))
    assert (await t.ledger.notices.by_id(row.id)).state == "RETRY"


async def test_qb08_rollback_timeout_reconciles_original_notice_after_lease(trade, monkeypatch):
    t = trade
    await t.waiting()
    await t.demo.mock_pay(t.mark)
    original = t.handler.handle

    async def broken(event):
        await original(event)
        async with t.db.read_session(force_primary=True) as session:
            monkeypatch.setattr(session, "rollback", AsyncMock(side_effect=TimeoutError))
        raise RuntimeError("controlled")

    monkeypatch.setattr(t.handler, "handle", broken)
    await t.dispatch()
    notice = await t.ledger.notices.by_order_event(t.order, "PAID")
    log = await t.ledger.logs.by_attempt(notice.id, 1)
    assert (notice.state, log.outcome) == ("UNKNOWN", "unknown")
    assert not (await t.demo.get(t.id)).paid
    with pytest.raises(ServiceException) as exc:
        await t.notices.retry(PayVersionReqVO(id=str(notice.id), version=notice.version))
    assert exc.value.error_code == Errors.NOTICE_RETRY_DENIED
    monkeypatch.setattr(t.handler, "handle", original)
    monkeypatch.setattr(t.ledger, "now", lambda: notice.next_at - timedelta(seconds=1))
    assert await t.dispatch() == 0
    monkeypatch.setattr(t.ledger, "now", lambda: notice.next_at)
    assert await t.dispatch() == 1
    pending = await t.ledger.notices.by_id(notice.id)
    assert (pending.state, pending.event_no) == ("PENDING", notice.event_no)
    assert not (await t.demo.get(t.id)).paid
    assert await t.dispatch() == 1
    assert (await t.demo.get(t.id)).paid
    assert (await t.ledger.notices.by_id(notice.id)).state == "DONE"
    assert [row.outcome for row in await t.ledger.logs.for_notice(notice.id)] == [
        "unknown",
        "not_executed",
        "committed",
    ]
    assert await t.dispatch() == 0


@pytest.mark.parametrize("case", ["applied", "success_log", "review", "missing_log"])
async def test_unknown_recovery_requires_consistent_business_and_log_evidence(
    trade, monkeypatch, case
):
    t = trade
    await t.waiting()
    await t.demo.mock_pay(t.mark)
    if case == "applied":
        await t.dispatch()
    else:
        # 在消费前中断，留下过期领取。成功日志与未生效的消费者不能同时作为重派依据。
        row = await t.ledger.notices.by_order_event(t.order, "PAID")
        claim = await t.notices._claim(row)
        await t.update(t.ledger.notices, row.id, lease_until=t.ledger.now() - timedelta(seconds=1))
        if case == "success_log":
            log = await t.ledger.logs.by_attempt(row.id, claim.attempts)
            await t.update(t.ledger.logs, log.id, outcome="committed", finished_at=t.ledger.now())
        elif case == "review":
            await t.update(t.ledger.orders, t.order, review_code="FACT_MISMATCH")
        else:
            await t.update(t.ledger.notices, row.id, attempts=claim.attempts + 1)
    row = await t.ledger.notices.by_order_event(t.order, "PAID")
    if case == "applied":
        await t.update(
            t.ledger.notices,
            row.id,
            state="UNKNOWN",
            last_code="RESULT_UNKNOWN",
            done_at=None,
            next_at=t.ledger.now(),
        )
    handle = AsyncMock()
    monkeypatch.setattr(t.handler, "handle", handle)
    assert await t.dispatch() == 1
    verified = await t.ledger.notices.by_id(row.id)
    assert verified.event_no == row.event_no and verified.next_at is None
    if case == "applied":
        assert verified.state == "DONE" and verified.done_at is not None
    else:
        assert (verified.state, verified.last_code) == ("UNKNOWN", "FACT_MISMATCH")
    assert await t.dispatch() == 0
    handle.assert_not_awaited()


async def test_qb09_permanent_failure_cannot_be_rescheduled(trade, monkeypatch):
    t = trade
    await t.waiting()
    await t.demo.mock_pay(t.mark)
    failure = DatabaseException().set_outcome(TransactionOutcome.ROLLED_BACK)
    failure.retryable = False
    monkeypatch.setattr(t.notices, "_consume", AsyncMock(side_effect=failure))
    await t.dispatch()
    dead = await t.ledger.notices.by_order_event(t.order, "PAID")
    assert dead.state == "DEAD"
    with pytest.raises(ServiceException) as exc:
        await t.notices.retry(PayVersionReqVO(id=str(dead.id), version=dead.version))
    assert exc.value.error_code == Errors.NOTICE_RETRY_DENIED
    assert (await t.ledger.notices.by_id(dead.id)).state == "DEAD"


async def test_qb10_audit_only_claims_do_not_consume_backoff(trade, monkeypatch):
    t = trade
    await t.waiting()
    await t.demo.mock_pay(t.mark)
    clock = t.ledger.now()
    monkeypatch.setattr(t.ledger, "now", lambda: clock)
    for _ in range(3):
        row = await t.ledger.notices.by_order_event(t.order, "PAID")
        claim = await t.notices._claim(row)
        clock = claim.lease_until + timedelta(seconds=1)
        await t.dispatch()
    handler = AsyncMock(side_effect=TimeoutError)
    monkeypatch.setattr(t.handler, "handle", handler)
    await t.dispatch()
    row = await t.ledger.notices.by_order_event(t.order, "PAID")
    assert row.state == "RETRY" and row.next_at == clock + timedelta(minutes=1)
    assert row.attempts == 7 and await t.count("logs") == [7]
    handler.assert_awaited_once()


async def test_qb11_conflicting_head_does_not_starve_batch(trade):
    t = trade
    await t.waiting()
    await t.demo.mock_pay(t.mark)
    first = await t.ledger.notices.by_order_event(t.order, "PAID")
    await t.update(t.ledger.demos, t.id, amount_fen=12346)
    t.create = t.create.model_copy(update={"request_key": "E" * 32})
    await t.waiting()
    await t.demo.mock_pay(t.mark)
    assert await t.dispatch() == 2
    assert await t.dispatch() == 0
    bad = await t.ledger.notices.by_id(first.id)
    assert bad.state == "DEAD" and bad.last_code == "DEMO_CONFLICT" and bad.next_at is None
    assert (await t.ledger.logs.by_attempt(first.id, 1)).result_code == "DEMO_CONFLICT"
    assert (await t.demo.get(t.id)).paid and await t.count("logs") == [2]


async def test_notice_database_outage_propagates(trade, monkeypatch):
    t = trade
    await t.waiting()
    await t.demo.mock_pay(t.mark)
    monkeypatch.setattr(t.notices, "_lock", AsyncMock(side_effect=DatabaseException()))
    with pytest.raises(DatabaseException):
        await t.dispatch()
    assert (await t.ledger.notices.by_order_event(t.order, "PAID")).state == "PENDING"
    assert await t.count("logs") == [0]

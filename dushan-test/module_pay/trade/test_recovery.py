from contextlib import asynccontextmanager
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest

from framework.common.exception import ServiceException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseException
from module_pay.channel.contract import PaymentFact, RefundFact
from module_pay.controller.admin.app.vo.pay_status_req_vo import PayStatusReqVO
from module_pay.controller.admin.channel.vo.pay_channel_create_req_vo import PayChannelCreateReqVO
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.enums.channel_result_enum import ChannelResult
from module_pay.definitions.enums.product_enum import Product
from module_pay.service.pay_config_service_impl import PayConfigServiceImpl


def fail_transaction(db, monkeypatch, outcome, *, skip=0):
    """选定外层写事务，提交后丢应答与回滚分开构造。"""
    original = db.transaction

    @asynccontextmanager
    async def fault(*args, **kwargs):
        nonlocal skip
        if skip or db.in_transaction():
            if not db.in_transaction():
                skip -= 1
            async with original(*args, **kwargs) as session:
                yield session
            return
        monkeypatch.setattr(db, "transaction", original)
        failure = DatabaseException().set_outcome(outcome)
        failure.retryable = outcome in (
            TransactionOutcome.NOT_EXECUTED,
            TransactionOutcome.ROLLED_BACK,
        )
        if outcome == TransactionOutcome.NOT_EXECUTED:
            raise failure
        async with original(*args, **kwargs) as session:
            yield session
            if outcome == TransactionOutcome.ROLLED_BACK:
                raise failure
        raise failure

    monkeypatch.setattr(db, "transaction", fault)


@pytest.mark.parametrize("outcome", list(TransactionOutcome))
async def test_channel_success_local_transaction_outcomes(trade, monkeypatch, outcome):
    t = trade
    await t.waiting()
    fact = await t.channel.mark(t.channel.submits[0])
    fail_transaction(t.db, monkeypatch, outcome)
    result = await t.receiver.accept_payment(fact)
    persisted = outcome in (TransactionOutcome.COMMITTED, TransactionOutcome.UNKNOWN)
    assert result == ("DUPLICATE" if persisted else "UNKNOWN")
    assert await t.count("receipts", "notices") == [int(persisted)] * 2
    with t.member():
        assert (await t.orders.submit(t.submit)).action == "NONE"
        await t.orders.sync(PayVersionReqVO(id=str(t.order), version=2), member=True, close=False)
    assert len(t.channel.submits) == 1
    assert (await t.ledger.order(t.order)).state == "PAID"
    assert await t.receiver.accept_payment(fact) == "DUPLICATE"
    await t.dispatch()
    original = t.channel.refund

    async def fault_after_refund(request):
        result = await original(request)
        fail_transaction(t.db, monkeypatch, outcome)
        return result

    monkeypatch.setattr(t.channel, "refund", fault_after_refund)
    body = await t.refund_body()
    refund = await t.demo.refund(body)
    assert refund.state == ("SUCCESS" if persisted else "UNKNOWN")
    assert await t.count("refunds", "notices") == [1, 1 + int(persisted)]
    assert await t.demo.refund(body) == refund
    await t.refunds.sync(int(refund.id), refund.version)
    assert (await t.ledger.order(t.order)).state == "REFUNDED"
    assert (await t.demo.refunds.get_refund("DEMO", int(refund.id))).state == "SUCCESS"
    assert (
        await t.receiver.accept_refund(await t.channel.query_refund(t.channel.refunds[0]))
        == "DUPLICATE"
    )
    assert len(t.channel.refunds) == 1
    assert await t.count("receipts", "refunds", "notices") == [1, 1, 2]


async def test_callback_before_submit_response(trade, monkeypatch):
    t = trade
    await t.new()
    original = t.channel.submit

    async def callback_first(request):
        result = await original(request)
        assert (await t.ledger.last(await t.ledger.order(t.order))).state == "SENDING"
        assert await t.receiver.accept_payment(await t.channel.mark(request)) == "COMMITTED"
        return result

    monkeypatch.setattr(t.channel, "submit", callback_first)
    with t.member():
        row = await t.orders.submit(t.submit)
    assert row.state == "PAID" and row.action == "NONE" and row.payload is None
    assert await t.count("receipts", "notices") == [1, 1]


async def test_lost_payment_and_refund_notifications_recovered_by_jobs(trade, monkeypatch):
    t = trade
    row = await t.waiting()
    with monkeypatch.context() as m:
        m.setattr(t.channel, "parse_notify", AsyncMock(side_effect=TimeoutError))
        with pytest.raises(TimeoutError):
            await t.channel.mark(t.channel.submits[0])
    assert await t.count("receipts", "notices") == [0, 0]
    await t.update(t.ledger.attempts, row.attempt_id, next_check_at=t.ledger.now())
    t.job.capabilities = {"pay.order.sync"}
    assert await t.orders.sweep() == 1
    t.job.capabilities = set()
    assert await t.dispatch() == 1
    with monkeypatch.context() as m:
        m.setattr(t.channel, "parse_notify", AsyncMock(side_effect=TimeoutError))
        body = await t.refund_body()
        refund = await t.demo.refund(body)
    assert refund.state == "UNKNOWN"
    assert (await t.ledger.order(t.order)).state == "REFUNDING"
    with pytest.raises(ServiceException) as exc:
        await t.refunds.retry("DEMO", int(refund.id), refund.version)
    assert exc.value.error_code == Errors.RETRY_DENIED
    await t.update(t.ledger.refunds, refund.id, next_check_at=t.ledger.now())
    t.job.capabilities = {"pay.refund.sync"}
    assert await t.refunds.sweep() == 1
    assert await t.refunds.sweep() == 0
    t.job.capabilities = set()
    assert await t.dispatch() == 1
    assert (await t.demo.get(t.id)).refunded
    assert len(t.channel.submits) == len(t.channel.refunds) == 1


async def test_expired_sender_and_query_lease_recheck_only(trade, monkeypatch):
    t = trade
    row = await t.waiting()
    ledger = t.ledger
    t.job.capabilities = {"pay.order.sync"}
    await t.update(
        ledger.attempts, int(row.attempt_id), state="SENDING", next_check_at=ledger.now()
    )
    original = t.channel.query
    inspected = []

    async def query(request):
        current = await ledger.attempts.by_id(row.attempt_id)
        inspected.append((current.state, current.version, current.lease_token))
        return await original(request)

    monkeypatch.setattr(t.channel, "query", query)
    await t.orders.sweep()
    assert inspected[0][0] == "UNKNOWN"
    task = await ledger.attempts.by_id(row.attempt_id)
    assert task.state == "WAITING" and task.check_count == 1
    async with t.db.transaction():
        assert await ledger.claim_query(task, manual=True)
    old = await ledger.attempts.by_id(row.attempt_id)
    await t.update(ledger.attempts, old.id, lease_until=ledger.now() - timedelta(seconds=1))
    fact = await t.channel.mark(t.channel.submits[0])
    await t.orders._record(t.channel.submits[0], fact, (old.id, old.version, old.lease_token))
    assert await t.count("receipts") == [0]
    await t.orders.sweep()
    assert inspected[-1][0] == "UNKNOWN" and inspected[-1][2] != old.lease_token
    assert (await ledger.order(t.order)).state == "PAID"
    assert len(t.channel.submits) == 1


async def test_retry_reuses_only_confirmed_failed_refund(trade, monkeypatch):
    t = trade
    body = await t.paid()

    async def reject(request):
        t.channel.refunds.append(request)
        unknown = await t.channel.query_refund(request)
        return unknown.model_copy(
            update=dict(
                result=ChannelResult.REJECTED,
                verified=frozenset({"MOCK"}),
                failure="PROVIDER_REJECTED",
            )
        )

    with monkeypatch.context() as m:
        m.setattr(t.channel, "refund", reject)
        failed = await t.demo.refund(body)
    assert failed.state == "FAILED" and (await t.ledger.order(t.order)).state == "PAID"
    await t.refunds.retry("DEMO", int(failed.id), failed.version)
    assert len(t.channel.refunds) == 2 and t.channel.refunds[0] == t.channel.refunds[1]
    assert (await t.demo.get(t.id)).order_state == "REFUNDED"
    assert await t.count("refunds", "notices") == [1, 2]


async def test_backlog_does_not_hide_expired_or_unconfirmed_orders(trade, monkeypatch):
    t = trade
    ledger = t.ledger
    now = ledger.now()
    ledger.settings = ledger.settings.model_copy(update={"scan_batch_size": 1})
    row = await t.waiting()
    await t.update(ledger.orders, t.order, expires_at=now - timedelta(minutes=10), state="CLOSING")
    await t.update(ledger.attempts, int(row.attempt_id), next_check_at=now + timedelta(minutes=3))
    t.create = t.create.model_copy(update={"request_key": "D" * 32})
    await t.new()
    await t.update(ledger.orders, t.order, expires_at=now - timedelta(minutes=2))
    t.job.capabilities = {"pay.order.sync"}
    await t.orders.sweep()
    assert (await ledger.order(t.order)).state == "CLOSED"
    t.job.capabilities = set()
    t.create = t.create.model_copy(update={"request_key": "E" * 32})
    reviewed = await t.waiting()
    await t.update(ledger.orders, t.order, review_code="FACT_MISMATCH")
    await t.update(
        ledger.attempts, int(reviewed.attempt_id), next_check_at=now - timedelta(minutes=5)
    )
    t.create = t.create.model_copy(update={"request_key": "F" * 32})
    latest = await t.waiting()
    await t.channel.mark(t.channel.submits[-1])
    await t.update(ledger.attempts, int(latest.attempt_id), next_check_at=now)
    t.job.capabilities = {"pay.order.sync"}
    queries = AsyncMock(wraps=t.channel.query)
    monkeypatch.setattr(t.channel, "query", queries)
    await t.orders.sweep()
    queries.assert_not_awaited()
    await t.orders.sweep()
    queries.assert_awaited_once_with(t.channel.submits[-1])
    assert (await ledger.order(t.order)).state == "PAID"


async def test_ambiguous_close_holds_slot_and_queries_original_number(trade, monkeypatch):
    t = trade
    row = await t.waiting()
    req = PayVersionReqVO(id=str(t.order), version=row.version)

    async def rejected(request):
        fact = await t.channel.query(request)
        return fact.model_copy(
            update={"result": ChannelResult.REJECTED, "failure": "PROVIDER_REJECTED"}
        )

    with monkeypatch.context() as m:
        m.setattr(t.channel, "close", rejected)
        with t.member():
            await t.orders.sync(req, member=True, close=True)
        assert (await t.ledger.order(t.order)).state == "CLOSING"
        assert (await t.ledger.attempts.by_id(int(row.attempt_id))).state == "UNKNOWN"
    await t.update(t.ledger.attempts, int(row.attempt_id), next_check_at=t.ledger.now())
    t.job.capabilities = {"pay.order.sync"}
    await t.orders.sweep()
    assert (await t.ledger.order(t.order)).state == "CLOSED"
    assert len(t.channel.submits) == 1


async def test_crash_before_refund_send_cannot_trigger_background_debit(trade, monkeypatch):
    t = trade
    body = await t.paid()
    with monkeypatch.context() as m:
        m.setattr(t.refunds, "_send", AsyncMock(side_effect=RuntimeError("interrupted")))
        with pytest.raises(RuntimeError, match="interrupted"):
            await t.demo.refund(body)
    refund = await t.demo.refund(body)
    assert refund.state == "PREPARED"
    await t.update(t.ledger.refunds, int(refund.id), next_check_at=t.ledger.now())
    t.job.capabilities = {"pay.refund.sync"}
    await t.refunds.sweep()
    assert not t.channel.refunds
    failed = await t.ledger.refunds.by_id(int(refund.id))
    assert failed.state == "FAILED"
    t.job.capabilities = set()
    await t.refunds.retry("DEMO", int(refund.id), failed.version)
    assert (
        len(t.channel.refunds) == 1 and t.channel.refunds[0].out_refund_no == failed.out_refund_no
    )


@pytest.mark.parametrize("outcome", list(TransactionOutcome))
async def test_consumer_transaction_outcomes(trade, monkeypatch, outcome):
    t = trade
    await t.waiting()
    await t.demo.mock_pay(t.mark)
    real = t.notices._consume

    async def fail_once(claim):
        fail_transaction(t.db, monkeypatch, outcome)
        await real(claim)

    with monkeypatch.context() as m:
        m.setattr(t.notices, "_consume", fail_once)
        await t.dispatch()
    paid = outcome in (TransactionOutcome.COMMITTED, TransactionOutcome.UNKNOWN)
    event = await t.ledger.notices.by_order_event(t.order, "PAID")
    log = await t.ledger.logs.by_attempt(event.id, 1)
    assert event.state == ("DONE" if paid else "RETRY")
    assert log.outcome == ("committed" if paid else outcome.value)
    assert (await t.demo.get(t.id)).paid == paid
    if not paid:
        await t.notices.retry(PayVersionReqVO(id=str(event.id), version=event.version))
        await t.dispatch()
    assert await t.dispatch() == 0
    assert (await t.demo.get(t.id)).version == 2
    assert (await t.ledger.notices.by_id(event.id)).attempts == (1 if paid else 2)
    assert len(t.channel.submits) == 1 and await t.count("receipts", "notices") == [1, 1]


@pytest.mark.parametrize(
    "outcome", [TransactionOutcome.NOT_EXECUTED, TransactionOutcome.ROLLED_BACK]
)
@pytest.mark.parametrize("operation", ["submit", "refund"])
async def test_qb05_definite_prepare_failure(trade, monkeypatch, outcome, operation):
    t = trade
    if operation == "refund":
        body = await t.paid()
    else:
        await t.new()
    fail_transaction(t.db, monkeypatch, outcome)
    with pytest.raises(DatabaseException) as exc:
        if operation == "refund":
            await t.demo.refund(body)
        else:
            with t.member():
                await t.orders.submit(t.submit)
    assert exc.value.outcome == outcome
    assert await t.count("attempts", "refunds") == [int(operation == "refund"), 0]
    assert len(t.channel.submits) == int(operation == "refund") and not t.channel.refunds


@pytest.mark.parametrize("outcome", [TransactionOutcome.COMMITTED, TransactionOutcome.UNKNOWN])
async def test_qb05_refund_claim_exit_before_send(trade, monkeypatch, outcome):
    t = trade
    body = await t.paid()
    fail_transaction(t.db, monkeypatch, outcome, skip=1)
    result = await t.demo.refund(body)
    row = await t.ledger.refunds.by_id(int(result.id))
    assert row.state == "FAILED" and (await t.ledger.order(t.order)).state == "PAID"
    assert not t.channel.refunds
    await t.refunds.retry("DEMO", int(result.id), row.version)
    assert [req.out_refund_no for req in t.channel.refunds] == [row.out_refund_no]
    assert (await t.ledger.order(t.order)).state == "REFUNDED"


async def test_qb05_payment_claim_exit_before_send(trade, monkeypatch):
    t = trade
    await t.new()
    fail_transaction(t.db, monkeypatch, TransactionOutcome.COMMITTED, skip=1)
    with t.member():
        result = await t.orders.submit(t.submit)
        row = await t.ledger.attempts.by_id(int(result.attempt_id))
        assert row.state == "PREPARED" and not t.channel.submits
        assert (await t.orders.submit(t.submit)).action == "MOCK"
    assert [req.out_trade_no for req in t.channel.submits] == [row.out_trade_no]


@pytest.mark.parametrize("result", ["PROCESSING", "REJECTED"])
@pytest.mark.parametrize(
    "conflict",
    [
        {"channel_refund_no": "R2"},
        {"trade_no": "DIFFERENT"},
        {"amount_fen": 1},
        {"original_amount_fen": 1},
    ],
)
async def test_qb06_conflicting_refund_evidence_keeps_original(
    trade, monkeypatch, result, conflict
):
    t = trade
    body = await t.paid()
    original = t.channel.query_refund

    async def processing(request):
        fact = await original(request)
        return RefundFact.model_validate(
            dict(fact.model_dump(), result="PROCESSING", channel_refund_no="R1", verified={"MOCK"})
        )

    async def changed(request):
        fact = await processing(request)
        values = dict(
            fact.model_dump(),
            result=result,
            failure="PROVIDER_REJECTED" if result == "REJECTED" else None,
        )
        return RefundFact.model_validate(dict(values, **conflict))

    monkeypatch.setattr(t.channel, "refund", processing)
    monkeypatch.setattr(t.channel, "query_refund", changed)
    refund = await t.demo.refund(body)
    await t.refunds.sync(int(refund.id), refund.version)
    row = await t.ledger.refunds.by_id(int(refund.id))
    order = await t.ledger.order(t.order)
    assert row.channel_refund_no == "R1" and row.state == "UNKNOWN"
    assert row.last_code == "FACT_MISMATCH" and row.next_check_at is not None
    assert order.review_code == "FACT_MISMATCH" and order.state == "REFUNDING"
    with pytest.raises(ServiceException) as exc:
        await t.refunds.retry("DEMO", int(refund.id), row.version)
    assert exc.value.error_code == Errors.REVIEW_REQUIRED


@pytest.mark.parametrize("failure", ["FACT_MISMATCH", "PROTOCOL_INVALID"])
async def test_qb07_close_with_failure_is_not_closed(trade, monkeypatch, failure):
    t = trade
    row = await t.waiting()

    async def inconsistent(request):
        closed = t.channel._payment(request, ChannelResult.CLOSED)
        return PaymentFact.model_validate(dict(closed.model_dump(), failure=failure))

    monkeypatch.setattr(t.channel, "close", inconsistent)
    with t.member():
        await t.orders.sync(
            PayVersionReqVO(id=str(t.order), version=row.version), member=True, close=True
        )
    order = await t.ledger.order(t.order)
    attempt = await t.ledger.attempts.by_id(int(row.attempt_id))
    assert order.state == "CLOSING" and order.closed_at is None
    assert attempt.state == "UNKNOWN" and attempt.last_code == failure
    if failure == "FACT_MISMATCH":
        assert order.review_code == "FACT_MISMATCH"
    else:
        assert order.review_code is None and attempt.next_check_at is not None


async def test_qb12_unaccepted_mock_is_not_payable(trade, monkeypatch):
    t = trade
    await t.new()
    crash = AsyncMock(side_effect=RuntimeError("controlled"))
    monkeypatch.setattr(t.channel, "submit", crash)
    with t.member(), pytest.raises(RuntimeError, match="controlled"):
        await t.orders.submit(t.submit)
    request = crash.await_args.args[0]
    task = await t.ledger.attempts.by_id(request.attempt_id)
    assert task.state == "SENDING" and not t.channel.results
    # 发送占用持有租约，推进到原定查证时间，保留领取令牌以验证过期接管。
    monkeypatch.setattr(t.ledger, "now", lambda: task.next_check_at)
    t.job.capabilities = {"pay.order.sync"}
    assert await t.orders.sweep() == 1
    t.job.capabilities = set()
    assert (await t.ledger.attempts.by_id(task.id)).state == "UNKNOWN"
    assert not (await t.demo.get(t.id)).can_mock_pay
    assert not (await t.channel.query(request)).verified
    with pytest.raises(ServiceException) as exc:
        await t.channel.mark(request)
    assert exc.value.error_code == Errors.MOCK_MARK_DENIED
    assert (await t.channel.close(request)).result == "UNKNOWN"
    assert not t.channel.results and await t.count("receipts", "notices") == [0, 0]
    crash.assert_awaited_once()


@pytest.mark.parametrize("outcome", [TransactionOutcome.COMMITTED, TransactionOutcome.UNKNOWN])
@pytest.mark.parametrize("operation", ["app", "channel", "create"])
async def test_qb14_config_commit_requires_primary_match(trade, monkeypatch, outcome, operation):
    t = trade
    config = PayConfigServiceImpl()
    config.ledger = t.ledger
    config.handlers = [t.handler]
    app = await t.ledger.apps.by_code("DEMO")
    if operation == "create":
        await t.second_channel(bind=False)
        write = config.create_channel
        req = PayChannelCreateReqVO(appId=str(app.id), product="ALI_PC", credentialRef="PRIMARY")
        conflict = Errors.PRODUCT_ALREADY_BOUND
        version = 1
    else:
        channel = await t.ledger.channels.by_product(app.id, Product.MOCK)
        row = app if operation == "app" else channel
        write = config.update_app if operation == "app" else config.update_channel
        req = PayStatusReqVO(id=str(row.id), version=row.version, status=0)
        conflict = Errors.VERSION_CONFLICT
        version = row.version + 1
    fail_transaction(t.db, monkeypatch, outcome)
    result = await write(req)
    assert (result.version, result.status) == (version, 0)
    fetch = config.app if operation == "app" else config.channel
    assert result == await fetch(int(result.id))
    with pytest.raises(ServiceException) as exc:
        await write(req)
    assert exc.value.error_code == conflict
    assert await t.count("channels") == [2 if operation == "create" else 1]


@pytest.mark.parametrize("difference", ["version", "credential_ref", "missing", "unreachable"])
async def test_qb14_config_does_not_guess_after_uncertain_commit(trade, monkeypatch, difference):
    t = trade
    config = PayConfigServiceImpl()
    config.ledger = t.ledger
    config.handlers = [t.handler]
    app = await t.ledger.apps.by_code("DEMO")
    channel = await t.ledger.channels.by_product(app.id, Product.MOCK)
    req = PayStatusReqVO(id=str(channel.id), version=channel.version, status=0)
    fetch = t.ledger.channels.by_id
    update = AsyncMock(wraps=t.ledger.channels.update_status)
    monkeypatch.setattr(t.ledger.channels, "update_status", update)

    async def reread(identifier, *, lock=False):
        if t.db.in_transaction():
            return await fetch(identifier, lock=lock)
        if difference == "missing":
            return None
        if difference == "unreachable":
            raise DatabaseException()
        current = await fetch(identifier)
        if difference == "version":
            current.version += 1
        else:
            current.credential_ref = "OTHER"
        return current

    monkeypatch.setattr(t.ledger.channels, "by_id", reread)
    fail_transaction(t.db, monkeypatch, TransactionOutcome.UNKNOWN)
    with pytest.raises(ServiceException) as exc:
        await config.update_channel(req)
    assert exc.value.error_code == Errors.RESULT_UNKNOWN
    update.assert_awaited_once()
    assert (await fetch(req.id)).version == req.version + 1


@pytest.mark.parametrize("operation", ["submit", "refund"])
@pytest.mark.parametrize(
    "outcome",
    [TransactionOutcome.COMMITTED, TransactionOutcome.UNKNOWN, TransactionOutcome.ROLLED_BACK],
)
async def test_b2_03_post_send_writeback(trade, monkeypatch, operation, outcome):
    t = trade
    rolled_back = outcome == TransactionOutcome.ROLLED_BACK
    if operation == "submit":
        await t.new()
        fail_transaction(t.db, monkeypatch, outcome, skip=2)
        with t.member():
            first = await t.orders.submit(t.submit)
            replay = await t.orders.submit(t.submit)
        assert replay.action == "NONE" and len(t.channel.submits) == 1
        request = t.channel.submits[0]
        row = await t.ledger.attempts.by_request(t.order, t.submit.request_key)
        assert row.out_trade_no == request.out_trade_no and int(first.attempt_id) == row.id
        if rolled_back:
            assert (
                first.action == "NONE" and row.state == "SENDING" and row.next_check_at is not None
            )
            await t.channel.mark(request)
            monkeypatch.setattr(t.ledger, "now", lambda: row.next_check_at)
            t.job.capabilities = {"pay.order.sync"}
            assert await t.orders.sweep() == 1
            assert (await t.ledger.order(t.order)).state == "PAID"
        else:
            assert first.action == "MOCK" and first.payload == f"mockpay:{request.attempt_id}"
            assert first.attempt_state == row.state == "WAITING"
        assert len(t.channel.submits) == 1
    else:
        body = await t.paid()
        with monkeypatch.context() as m:
            m.setattr(t.channel, "parse_notify", AsyncMock(side_effect=TimeoutError))
            fail_transaction(t.db, m, outcome, skip=2)
            refund = await t.demo.refund(body)
        assert refund == await t.demo.refund(body)
        row = await t.ledger.refunds.by_id(int(refund.id))
        assert refund.state == row.state == ("SENDING" if rolled_back else "UNKNOWN")
        assert (
            row.next_check_at is not None
            and row.out_refund_no == t.channel.refunds[0].out_refund_no
        )
        assert (await t.ledger.order(t.order)).state == "REFUNDING"
        monkeypatch.setattr(t.ledger, "now", lambda: row.next_check_at)
        t.job.capabilities = {"pay.refund.sync"}
        assert await t.refunds.sweep() == 1
        assert (await t.ledger.order(t.order)).state == "REFUNDED"
        assert len(t.channel.refunds) == 1 and await t.count("refunds", "notices") == [1, 2]


@pytest.mark.parametrize("operation", ["submit", "refund"])
@pytest.mark.parametrize("fault", ["unreachable", "wrong_number"])
async def test_b2_03_unreliable_primary_after_send_is_unknown(trade, monkeypatch, operation, fault):
    t = trade
    if operation == "submit":
        await t.new()
    else:
        body = await t.paid()
    mapper = t.ledger.attempts if operation == "submit" else t.ledger.refunds
    find = mapper.find

    async def unreliable(*conditions, **kwargs):
        if fault == "unreachable":
            raise DatabaseException()
        current = await find(*conditions, **kwargs)
        if operation == "submit":
            current.out_trade_no = "OTHER"
        else:
            current.out_refund_no = "OTHER"
        return current

    original = t.ledger.change_task

    async def fail_readback(row, **values):
        await original(row, **values)
        if values["state"] in ("WAITING", "UNKNOWN"):
            # 提交后主库不可用或原号不符，调用方只能得到受控未明结论。
            m.setattr(mapper, "find", unreliable)

    with monkeypatch.context() as m:
        m.setattr(t.ledger, "change_task", fail_readback)
        m.setattr(t.channel, "parse_notify", AsyncMock(side_effect=TimeoutError))
        fail_transaction(t.db, m, TransactionOutcome.UNKNOWN, skip=2)
        with pytest.raises(ServiceException) as exc:
            if operation == "submit":
                with t.member():
                    await t.orders.submit(t.submit)
            else:
                await t.demo.refund(body)
        assert exc.value.error_code == Errors.RESULT_UNKNOWN
    assert len(t.channel.submits) == 1 and len(t.channel.refunds) == int(operation == "refund")


async def test_r2_01_takeover_rolls_back_with_receipt(trade, monkeypatch):
    t = trade
    await t.new()
    with monkeypatch.context() as m:
        m.setattr(t.orders, "_record", AsyncMock(side_effect=RuntimeError("interrupted")))
        with t.member(), pytest.raises(RuntimeError, match="interrupted"):
            await t.orders.submit(t.submit)
    request = t.channel.submits[0]
    fact = await t.channel.mark(request)
    task = await t.ledger.attempts.by_id(request.attempt_id)
    monkeypatch.setattr(t.ledger, "now", lambda: task.lease_until)
    t.job.capabilities = {"pay.notify.accept"}
    with monkeypatch.context() as m:
        fail_transaction(t.db, m, TransactionOutcome.ROLLED_BACK)
        assert await t.receiver.accept_payment(fact) == "UNKNOWN"
    original = await t.ledger.attempts.by_id(task.id)
    assert (original.state, original.version, original.lease_token) == (
        "SENDING",
        task.version,
        task.lease_token,
    )
    assert await t.count("receipts", "notices") == [0, 0]
    assert await t.receiver.accept_payment(fact) == "COMMITTED"
    assert await t.receiver.accept_payment(fact) == "DUPLICATE"
    current = await t.ledger.attempts.by_id(task.id)
    assert current.state == "PAID" and current.lease_token is None and current.lease_until is None
    assert current.check_count == 0 and await t.count("receipts", "notices") == [1, 1]


@pytest.mark.parametrize("fault", ["unknown", "expired", "twice"])
async def test_r2_02_unsent_preserves_uncertain_or_expired_claim(trade, monkeypatch, fault):
    t = trade
    driver = await t.second_channel()
    await t.new()
    original = t.db.transaction
    writes = 0

    @asynccontextmanager
    async def faulting(*args, **kwargs):
        nonlocal writes
        if t.db.in_transaction():
            async with original(*args, **kwargs) as session:
                yield session
            return
        writes += 1
        if writes <= 2 or writes == 4 and fault != "twice":
            async with original(*args, **kwargs) as session:
                yield session
            return
        # 首次回写真回滚，另测报告未明、补写前到期和第二次也失败。
        async with original(*args, **kwargs) as session:
            if fault == "expired":
                task = await t.ledger.attempts.by_request(t.order, t.submit.request_key)
                deadline = task.lease_until
            yield session
            if fault == "expired":
                monkeypatch.setattr(t.ledger, "now", lambda: deadline)
            outcome = (
                TransactionOutcome.UNKNOWN if fault == "unknown" else TransactionOutcome.ROLLED_BACK
            )
            raise DatabaseException().set_outcome(outcome)

    driver.submit.side_effect = ServiceException(Errors.PROVIDER_UNAVAILABLE)
    monkeypatch.setattr(t.db, "transaction", faulting)
    req = t.submit.model_copy(update={"product": Product.ALI_PC})
    with t.member():
        result = await t.orders.submit(req)
    row = await t.ledger.attempts.by_id(int(result.attempt_id))
    assert result.attempt_state == row.state == "SENDING"
    assert row.lease_token is not None and row.next_check_at is not None
    assert row.out_trade_no == driver.submit.await_args.args[0].out_trade_no
    driver.submit.assert_awaited_once()
    assert writes == (3 if fault == "unknown" else 4)


@pytest.mark.parametrize("fault", ["identity", "manual", "database"])
async def test_r2_03_defer_only_missing_ref_in_job(trade, monkeypatch, fault):
    t = trade
    ledger = t.ledger
    waiting = await t.waiting()
    attempt_id = int(waiting.attempt_id)
    await t.update(ledger.attempts, attempt_id, next_check_at=ledger.now())
    task = await ledger.attempts.by_id(attempt_id)
    if fault == "database":
        monkeypatch.setattr(ledger, "payment", AsyncMock(side_effect=DatabaseException()))
        t.job.capabilities = {"pay.order.sync"}
        with pytest.raises(DatabaseException):
            await t.orders.sweep()
    else:
        if fault == "identity":
            await t.update(
                ledger.channels, task.channel_id, credential_ref="MISSING", merchant_no="OTHER"
            )
            t.job.capabilities = {"pay.order.sync"}
            operation = t.orders.sweep()
        else:
            await t.update(ledger.channels, task.channel_id, credential_ref="MISSING")
            operation = t.orders.sync(
                PayVersionReqVO(id=str(t.order), version=waiting.version), member=False, close=False
            )
        with pytest.raises(ServiceException) as exc:
            await operation
        assert exc.value.error_code == Errors.BINDING_INVALID
    row = await ledger.attempts.by_id(task.id)
    assert (row.version, row.next_check_at, row.state) == (
        task.version,
        task.next_check_at,
        "WAITING",
    )
    assert row.lease_token is None and await t.count("receipts", "notices") == [0, 0]

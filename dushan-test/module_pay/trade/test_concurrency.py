import asyncio
import os
from contextlib import asynccontextmanager
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from loguru import logger
from redis.asyncio import Redis

from fixtures.resource_ownership import owned_redis_database
from framework.common.exception import ServiceException
from framework.starter_cache.public import CacheHandler
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException
from module_pay.channel.contract import PaymentFact, RefundFact
from module_pay.channel.mock.mock_channel import MockChannel
from module_pay.config.pay_settings import PaySettings
from module_pay.controller.admin.channel.vo.pay_channel_update_req_vo import PayChannelUpdateReqVO
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.enums.product_enum import Product
from module_pay.service.pay_config_service_impl import PayConfigServiceImpl

# 只有真实行锁可验证并发领取，单连接替身不能证明互斥。
pytestmark = pytest.mark.parametrize("trade", ["mysql"], indirect=True)


async def race(t, *actions):
    start = asyncio.Barrier(len(actions))

    async def request(action):
        with t.db.scope(account_id=t.user.account_id):
            await start.wait()
            try:
                return await action
            except ServiceException as exc:
                return exc.error_code

    async with asyncio.timeout(30):
        return await asyncio.gather(*(request(action) for action in actions))


async def test_concurrent_create_and_different_products(trade):
    t = trade
    other = await t.second_channel()
    a, b = await race(t, t.demo.create(t.create), t.demo.create(t.create))
    assert a == b and await t.count("demos", "orders") == [1, 1]
    await t.new()
    second = t.submit.model_copy(update={"request_key": "D" * 32, "product": Product.ALI_PC})
    with t.member():
        results = await race(t, t.orders.submit(t.submit), t.orders.submit(second))
    assert results.count(Errors.VERSION_CONFLICT) == 1
    assert len(t.channel.submits) + other.submit.await_count == 1
    assert (await t.ledger.order(t.order)).attempt_count == 1
    assert await t.count("attempts") == [1]


async def test_pay_wins_race_after_preclose_query(trade, monkeypatch):
    t = trade
    await t.waiting()
    original = t.channel.close
    queried = asyncio.Event()
    proceed = asyncio.Event()

    async def close(request):
        queried.set()
        await proceed.wait()
        return await original(request)

    monkeypatch.setattr(t.channel, "close", close)

    async def pay():
        await queried.wait()
        fact = await t.channel.mark(t.channel.submits[0])
        accepted = await t.receiver.accept_payment(fact)
        proceed.set()
        return accepted

    with t.member():
        results = await race(
            t,
            t.orders.sync(PayVersionReqVO(id=str(t.order), version=2), member=True, close=True),
            pay(),
        )
    assert results == [None, "COMMITTED"]
    assert (await t.ledger.order(t.order)).state == "PAID"
    assert await t.count("receipts", "notices") == [1, 1]


async def test_same_key_duplicate_fact_query_and_refund_race(trade):
    t = trade
    await t.new()
    with t.member():
        submits = await race(t, t.orders.submit(t.submit), t.orders.submit(t.submit))
    assert sorted(row.action for row in submits) == ["MOCK", "NONE"]
    fact = await t.channel.mark(t.channel.submits[0])
    with t.member():
        results = await race(
            t,
            t.receiver.accept_payment(fact),
            t.receiver.accept_payment(fact),
            t.orders.sync(PayVersionReqVO(id=str(t.order), version=2), member=True, close=False),
        )
    assert results[0] in ("COMMITTED", "DUPLICATE") and results[1] in ("COMMITTED", "DUPLICATE")
    assert results[2] is None
    event = await t.ledger.notices.by_order_event(t.order, "PAID")
    t.job.capabilities = {"pay.notice.dispatch"}
    await race(t, t.notices.dispatch(event), t.notices.dispatch(event))
    t.job.capabilities = set()
    assert await t.count("attempts", "receipts", "notices", "logs") == [1, 1, 1, 1]
    body = await t.refund_body()
    refunds = await race(t, t.demo.refund(body), t.demo.refund(body))
    assert refunds[0].id == refunds[1].id and len(t.channel.refunds) == 1
    assert await t.count("refunds", "notices") == [1, 2]
    assert (await t.ledger.order(t.order)).state == "REFUNDED"


async def test_qb01_query_second_charge_after_callback(trade, monkeypatch):
    t = trade
    await t.waiting()
    request = t.channel.submits[0]
    first = await t.channel.mark(request)
    second = first.model_copy(update={"trade_no": "MSECOND"})
    queried = asyncio.Event()
    committed = asyncio.Event()

    async def query(_request):
        queried.set()
        await committed.wait()
        return second

    async def callback():
        await queried.wait()
        assert await t.receiver.accept_payment(first) == "COMMITTED"
        committed.set()

    monkeypatch.setattr(t.channel, "query", query)
    req = PayVersionReqVO(id=str(t.order), version=2)
    assert await race(t, t.orders.sync(req, member=False, close=False), callback()) == [None, None]
    receipts = await t.ledger.receipts.for_attempt(request.attempt_id)
    assert [(r.trade_no, r.disposition) for r in receipts] == [
        (first.trade_no, "APPLIED"),
        ("MSECOND", "REVIEW"),
    ]
    assert await t.receiver.accept_payment(second) == "DUPLICATE"
    order = await t.ledger.order(t.order)
    assert order.review_code == "FACT_MISMATCH" and order.paid_seq == 1
    await t.dispatch()
    assert await t.count("receipts", "notices", "logs") == [2, 1, 0]
    assert not (await t.demo.get(t.id)).paid


@pytest.mark.parametrize("via", ["response", "manual", "job"])
async def test_qb02_inflight_refund_survives_payment_review(trade, monkeypatch, via):
    t = trade
    body = await t.paid()
    original = t.channel.refund

    async def refund(request):
        result = await original(request)
        first = await t.channel.query(request.payment)
        assert (
            await t.receiver.accept_payment(first.model_copy(update={"trade_no": "MSECOND"}))
            == "COMMITTED"
        )
        if via != "response":
            raise TimeoutError
        return result

    monkeypatch.setattr(t.channel, "refund", refund)
    result = await t.demo.refund(body)
    identifier = int(result.id)
    if via == "manual":
        await t.refunds.sync(identifier, result.version)
    elif via == "job":
        await t.update(t.ledger.refunds, identifier, next_check_at=t.ledger.now())
        t.job.capabilities = {"pay.refund.sync"}
        await t.refunds.sweep()
        t.job.capabilities = set()
    assert (await t.ledger.refunds.by_id(identifier)).state == "SUCCESS"
    assert (
        await t.receiver.accept_refund(await t.channel.query_refund(t.channel.refunds[0]))
        == "DUPLICATE"
    )
    order = await t.ledger.order(t.order)
    assert order.state == "REFUNDED" and order.review_code == "FACT_MISMATCH"
    await t.dispatch()
    assert not (await t.demo.get(t.id)).refunded
    assert len(t.channel.refunds) == 1 and await t.count("refunds", "notices", "logs") == [1, 2, 1]


async def test_qb03_refund_rejects_outer_write_transaction(trade, monkeypatch):
    t = trade
    body = await t.paid()
    send = AsyncMock(side_effect=TimeoutError)
    with monkeypatch.context() as m:
        m.setattr(t.channel, "refund", send)
        with pytest.raises(DatabaseException) as exc:
            async with t.db.transaction():
                await t.demo.refunds.create_refund(
                    "DEMO", t.order, body.biz_refund_no, 12345, body.reason_code, body.order_version
                )
        assert exc.value.error_code == DatabaseErrorCodes.OPERATION_FORBIDDEN
        send.assert_not_awaited()
    assert await t.count("refunds", "notices") == [0, 1]
    assert (await t.ledger.order(t.order)).state == "PAID"
    assert (await t.demo.refund(body)).state == "SUCCESS"
    assert len(t.channel.refunds) == 1


async def test_qb04_manual_sync_does_not_steal_live_submit(trade, monkeypatch):
    t = trade
    await t.new()
    submit = t.channel.submit
    query = AsyncMock(wraps=t.channel.query)

    async def sending(request):
        result = await submit(request)
        await t.orders.sync(PayVersionReqVO(id=str(t.order), version=2), member=True, close=False)
        return result

    monkeypatch.setattr(t.channel, "submit", sending)
    monkeypatch.setattr(t.channel, "query", query)
    with t.member():
        result = await t.orders.submit(t.submit)
        assert result.action == "MOCK"
        assert (await t.orders.submit(t.submit)).action == "NONE"
    query.assert_not_awaited()


async def test_qb04_manual_sync_preserves_refund_rejection(trade, monkeypatch):
    t = trade
    body = await t.paid()
    query = t.channel.query_refund
    spy = AsyncMock(wraps=query)

    async def sending(request):
        row = await t.ledger.refunds.by_out_refund_no(request.out_refund_no)
        await t.refunds.sync(row.id, row.version)
        missing = await query(request)
        return RefundFact.model_validate(
            dict(
                missing.model_dump(),
                result="REJECTED",
                failure="PROVIDER_REJECTED",
                verified={"MOCK"},
            )
        )

    monkeypatch.setattr(t.channel, "refund", sending)
    monkeypatch.setattr(t.channel, "query_refund", spy)
    assert (await t.demo.refund(body)).state == "FAILED"
    assert (await t.ledger.order(t.order)).state == "PAID"
    spy.assert_not_awaited()


async def test_qb12_redis_mock_terminal_is_atomic(trade, monkeypatch):
    t = trade
    await t.waiting()
    request = t.channel.submits[0]
    channel = MockChannel()
    channel.settings = t.ledger.settings
    channel.cache = CacheHandler()
    with owned_redis_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"], db=0, purpose="pay_mock_settlement"
    ) as (resources, _, _):
        async with Redis(
            host="127.0.0.1", port=resources["redis_port"], db=0, decode_responses=True
        ) as client:
            monkeypatch.setattr(channel.cache, "get_client", lambda key: client)
            assert (await channel.query(request)).result == "UNKNOWN"
            with pytest.raises(ServiceException) as exc:
                await channel.mark(request)
            assert exc.value.error_code == Errors.MOCK_MARK_DENIED
            assert (await channel.submit(request)).payment_action.action == "MOCK"
            assert (await channel.query(request)).result == "PROCESSING"
            mark, closed = await race(t, channel.mark(request), channel.close(request))
            terminal = await channel.query(request)
            assert closed == terminal == await channel.close(request)
            if terminal.result == "SUCCESS":
                assert terminal == mark == await channel.mark(request)
            else:
                assert terminal.result == "CLOSED" and mark == Errors.MOCK_MARK_DENIED
            replay = await channel.submit(request)
            assert replay.payment_action.action == "NONE" and replay.fact == terminal


@pytest.mark.parametrize("operation", ["submit", "retry"])
async def test_b2_01_rollback_cannot_release_another_sender(trade, monkeypatch, operation):
    t = trade
    rolled_back, sent, compensated = asyncio.Event(), asyncio.Event(), asyncio.Event()
    leases = []
    if operation == "submit":
        await t.new()
        with t.member():
            identifier, _ = await t.orders._prepare(t.submit, 201)
        mapper = t.ledger.attempts
        invoke = t.channel.submit
        operation_name = "submit"

        async def send():
            return await t.orders.submit(t.submit)
    else:
        body = await t.paid()

        async def reject(request):
            unknown = await t.channel.query_refund(request)
            return RefundFact.model_validate(
                dict(
                    unknown.model_dump(),
                    result="REJECTED",
                    failure="PROVIDER_REJECTED",
                    verified={"MOCK"},
                )
            )

        with monkeypatch.context() as m:
            m.setattr(t.channel, "refund", reject)
            failed = await t.demo.refund(body)
        assert failed.state == "FAILED"
        req = PayVersionReqVO(id=failed.id, version=failed.version)
        identifier = int(failed.id)
        mapper = t.ledger.refunds
        invoke = t.channel.refund
        operation_name = "refund"

        async def send():
            return await t.refunds.retry("DEMO", req.id, req.version)

    original = t.db.transaction

    @asynccontextmanager
    async def rollback_owner(*args, **kwargs):
        if t.db.in_transaction():
            async with original(*args, **kwargs) as session:
                yield session
            return
        try:
            async with original(*args, **kwargs) as session:
                yield session
                row = await mapper.by_id(identifier, lock=True)
                if row.state != "SENDING":
                    return
                leases.append((row.version, row.lease_token))
                raise RuntimeError("abort first claim")
        except RuntimeError as exc:
            assert str(exc) == "abort first claim"
        monkeypatch.setattr(t.db, "transaction", original)
        rolled_back.set()
        await sent.wait()
        raise DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)

    async def delay_response(request):
        result = await invoke(request)
        row = await mapper.by_id(identifier)
        leases.append((row.version, row.lease_token))
        sent.set()
        await compensated.wait()
        return result

    async def first():
        try:
            return await send()
        finally:
            compensated.set()

    async def second():
        await rolled_back.wait()
        return await send()

    monkeypatch.setattr(t.db, "transaction", rollback_owner)
    monkeypatch.setattr(t.channel, operation_name, delay_response)
    if operation == "submit":
        with t.member():
            a, b = await race(t, first(), second())
            replay = await send()
        assert len(t.channel.submits) == 1
        assert (a.action, b.action, replay.action) == ("NONE", "MOCK", "NONE")
        assert (await mapper.by_id(identifier)).state == "WAITING"
    else:
        a, b = await race(t, first(), second())
        assert a.id == b.id == identifier
        assert (a.state, b.state) == ("SENDING", "SUCCESS")
        assert (await mapper.by_id(identifier)).state == "SUCCESS"
        assert len(t.channel.refunds) == 1
        assert (
            await t.receiver.accept_refund(await t.channel.query_refund(t.channel.refunds[0]))
            == "DUPLICATE"
        )
        assert (await t.ledger.order(t.order)).state == "REFUNDED"
        assert await t.count("refunds", "notices") == [1, 2]
    assert leases[0][0] == leases[1][0]
    assert leases[0][1] != leases[1][1] and all(token for _, token in leases)
    assert (await t.ledger.order(t.order)).review_code is None


@pytest.mark.parametrize(
    "stage", ["mock_query", "ali_query", "refund", "missing_ref", "missing_current"]
)
async def test_b2_02_success_crosses_rotation(trade, monkeypatch, stage):
    t = trade
    config = PayConfigServiceImpl()
    config.ledger = t.ledger
    captured, rotated = asyncio.Event(), asyncio.Event()
    if stage == "ali_query":
        driver = await t.second_channel()
        await t.new()
        with t.member():
            waiting = await t.orders.submit(t.submit.model_copy(update={"product": Product.ALI_PC}))
        request = driver.submit.await_args.args[0]
        fact = PaymentFact(
            binding=request.binding,
            out_trade_no=request.out_trade_no,
            trade_no="A12345",
            amount_fen=request.amount_fen,
            currency=request.currency,
            occurred_at=t.ledger.now(),
            result="SUCCESS",
            verified={"SIGNATURE", "TRADE", "AMOUNT", "MERCHANT", "APP"},
            failure=None,
        )
        driver.query = AsyncMock(return_value=fact)
    elif stage == "refund":
        driver = t.channel
        body = await t.paid()
        request = t.channel.submits[0]
    else:
        driver = t.channel
        waiting = await t.waiting()
        request = t.channel.submits[0]
        await t.channel.mark(request)

    binding = request.binding
    old = t.ledger.credential(binding.product, binding.credential_ref)
    new = old.model_copy(update={"credential_ref": "ROTATED"})
    settings = PaySettings.model_validate(
        dict(t.ledger.settings, credentials=(*t.ledger.settings.credentials, new))
    )
    t.ledger.settings = t.channel.settings = settings
    operation = "refund" if stage == "refund" else "query"
    call = driver.refund if stage == "refund" else driver.query

    async def delay(req):
        value = await call(req)
        assert value.result == "SUCCESS" and value.binding == binding
        captured.set()
        await rotated.wait()
        return value

    async def rotate():
        await captured.wait()
        current = await t.ledger.channels.by_id(binding.channel_id)
        await config.update_channel(
            PayChannelUpdateReqVO(
                id=str(current.id), version=current.version, credentialRef=new.credential_ref
            )
        )
        if stage == "missing_ref":
            t.ledger.settings = PaySettings.model_validate(dict(settings, credentials=(new,)))
        elif stage == "missing_current":
            t.ledger.settings = PaySettings.model_validate(dict(settings, credentials=(old,)))
        rotated.set()

    with monkeypatch.context() as m:
        m.setattr(driver, operation, delay)
        if stage == "refund":
            action = t.demo.refund(body)
        else:
            action = t.orders.sync(
                PayVersionReqVO(id=str(t.order), version=waiting.version), member=False, close=False
            )
        result, _ = await race(t, action, rotate())
    order = await t.ledger.order(t.order)
    assert order.review_code is None
    if stage in ("missing_ref", "missing_current"):
        attempt = await t.ledger.last(order)
        assert attempt.state == "UNKNOWN" and attempt.next_check_at is not None
        assert await t.count("receipts", "notices") == [0, 0]
        t.ledger.settings = settings
        await t.orders.sync(
            PayVersionReqVO(id=str(t.order), version=order.version), member=False, close=False
        )
        order = await t.ledger.order(t.order)
    if stage == "refund":
        assert order.state == "REFUNDED" and result.state == "SUCCESS"
        assert len(t.channel.refunds) == 1
    else:
        assert order.state == "PAID"
    assert await t.count("receipts", "notices") == [1, 2 if stage == "refund" else 1]
    assert await t.dispatch() == 1
    demo = await t.demo.get(t.id)
    assert demo.paid and demo.refunded == (stage == "refund")


@pytest.mark.parametrize("refund", [False, True], ids=["payment", "refund"])
@pytest.mark.parametrize("different", [False, True], ids=["normal", "mismatch"])
@pytest.mark.parametrize("seconds", [-1, 1], ids=["live", "expired"])
async def test_r2_01_independent_callback_before_sweep(
    trade, monkeypatch, refund, different, seconds
):
    """同一原号在渠道存正常成功，差异回调先到，查证和派发均在其后。"""
    t = trade
    ledger = t.ledger
    channel = MockChannel()
    channel.cache = CacheHandler()
    with owned_redis_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"], db=0, purpose="pay_callback"
    ) as (resources, _, _):
        async with Redis(
            host="127.0.0.1", port=resources["redis_port"], db=0, decode_responses=True
        ) as client:
            monkeypatch.setattr(channel.cache, "get_client", lambda key: client)
            monkeypatch.setattr(t.channel, "_exchange", channel._exchange)
            send = t.channel.refund if refund else t.channel.submit

            async def interrupted(request):
                await send(request)
                raise RuntimeError("accepted")

            if refund:
                body = await t.paid()
                monkeypatch.setattr(t.channel, "refund", interrupted)
                with pytest.raises(RuntimeError, match="accepted"):
                    await t.demo.refund(body)
                request = t.channel.refunds[0]
                row = await ledger.refunds.by_out_refund_no(request.out_refund_no)
                fact = await t.channel.query_refund(request)
                accept = t.receiver.accept_refund
                if different:
                    fact = fact.model_copy(update={"amount_fen": 1})
            else:
                await t.new()
                monkeypatch.setattr(t.channel, "submit", interrupted)
                with t.member(), pytest.raises(RuntimeError, match="accepted"):
                    await t.orders.submit(t.submit)
                request = t.channel.submits[0]
                row = await ledger.attempts.by_id(request.attempt_id)
                fact = await t.channel.mark(request)
                accept = t.receiver.accept_payment
                if different:
                    fact = fact.model_copy(update={"trade_no": "MSECOND", "amount_fen": 1})
            assert (
                fact.result == "SUCCESS" and row.state == "SENDING" and row.lease_token is not None
            )
            deadline = row.lease_until
            now = deadline + timedelta(seconds=seconds)
            monkeypatch.setattr(ledger, "now", lambda: now)
            t.job.capabilities = {"pay.notify.accept"}
            if seconds > 0:
                # 过期发送者持有原令牌，不能借独立回调的权限写入。
                token = ledger.claim.set((row.id, row.version, row.lease_token))
                try:
                    assert await accept(fact) == "UNKNOWN"
                finally:
                    ledger.claim.reset(token)
                assert (await ledger.order(t.order)).review_code is None

            async def callback():
                assert ledger.claim.get() is None
                return await accept(fact)

            (result,) = await race(t, callback())
            before = await ledger.order(t.order)
            mapper = ledger.refunds if refund else ledger.attempts
            confirmed = await mapper.by_id(row.id)
            now = deadline + timedelta(seconds=1)
            if refund:
                t.job.capabilities = {"pay.refund.sync"}
                await t.refunds.sweep()
            else:
                t.job.capabilities = {"pay.order.sync"}
                await t.orders.sweep()
            t.job.capabilities = set()
            await t.dispatch()
            demo = await t.demo.get(t.id)
            assert (demo.refunded if refund else demo.paid) == (not different)
            assert result == ("REJECTED" if refund and different else "COMMITTED")
            assert before.review_code == ("FACT_MISMATCH" if different else None)
            if seconds > 0:
                assert confirmed.lease_token is None and confirmed.lease_until is None
                assert confirmed.check_count == 0
                if different:
                    assert confirmed.state == "UNKNOWN" and confirmed.next_check_at is not None
            order = await ledger.order(t.order)
            assert order.review_code == before.review_code
            if refund:
                assert order.state == "REFUNDED" and demo.paid and len(t.channel.refunds) == 1
                assert await t.count("refunds", "notices") == [1, 2]
            else:
                receipts = await ledger.receipts.for_attempt(row.id)
                assert [(r.disposition, r.trade_no, r.amount_fen) for r in receipts] == [
                    ("REVIEW" if different else "APPLIED", fact.trade_no, fact.amount_fen)
                ]
                assert await t.count("notices") == [int(not different)]
            assert len(t.channel.submits) == 1


async def test_r2_03_missing_current_ref_does_not_block_batch(trade, monkeypatch):
    t = trade
    ledger = t.ledger
    driver = await t.second_channel()
    await t.new()
    first = t.order
    with t.member():
        waiting = await t.orders.submit(t.submit.model_copy(update={"product": Product.ALI_PC}))
    request = driver.submit.await_args.args[0]
    stale = ledger.settings
    old = ledger.credential(Product.ALI_PC, request.binding.credential_ref)
    new = old.model_copy(update={"credential_ref": "ROTATED"})
    current = PaySettings.model_validate(dict(stale, credentials=(*stale.credentials, new)))
    ledger.settings = current
    config = PayConfigServiceImpl()
    config.ledger = ledger

    async def query(req):
        assert req.out_trade_no == request.out_trade_no
        fact = PaymentFact(
            binding=req.binding,
            out_trade_no=req.out_trade_no,
            trade_no="A12345",
            amount_fen=req.amount_fen,
            currency=req.currency,
            occurred_at=ledger.now(),
            result="SUCCESS",
            verified={"SIGNATURE", "TRADE", "AMOUNT", "MERCHANT", "APP"},
            failure=None,
        )
        if req.binding == request.binding:
            # 成功查单回写前另一作用域已轮换，本节点之后多轮仍只有旧引用。
            with t.db.scope(account_id=t.user.account_id):
                channel = await ledger.channels.by_id(req.binding.channel_id)
                await config.update_channel(
                    PayChannelUpdateReqVO(
                        id=str(channel.id),
                        version=channel.version,
                        credentialRef=new.credential_ref,
                    )
                )
            ledger.settings = stale
        return fact

    driver.query = AsyncMock(side_effect=query)
    await t.orders.sync(
        PayVersionReqVO(id=str(first), version=waiting.version), member=False, close=False
    )
    attempt = await ledger.attempts.by_id(int(waiting.attempt_id))
    assert attempt.state == "UNKNOWN" and attempt.next_check_at is not None
    t.create = t.create.model_copy(update={"request_key": "D" * 32})
    second = await t.waiting()
    await t.channel.mark(t.channel.submits[0])
    mock_query = AsyncMock(wraps=t.channel.query)
    monkeypatch.setattr(t.channel, "query", mock_query)
    now = attempt.next_check_at + timedelta(seconds=1)
    await t.update(ledger.attempts, int(second.attempt_id), next_check_at=now)
    monkeypatch.setattr(ledger, "now", lambda: now)
    due = await ledger.attempts.due(now, ledger.settings.scan_batch_size)
    assert [r.id for r in due] == [attempt.id, int(second.attempt_id)]
    t.job.capabilities = {"pay.order.sync"}
    with patch.object(logger, "warning") as warning:
        assert await t.orders.sweep() == 2
        warning.assert_any_call("pay.order {} BINDING_INVALID", first)
    assert (await ledger.order(t.order)).state == "PAID"
    mock_query.assert_awaited_once_with(t.channel.submits[0])
    deferred = await ledger.attempts.by_id(attempt.id)
    assert (deferred.state, deferred.last_code) == ("UNKNOWN", "BINDING_INVALID")
    assert deferred.out_trade_no == request.out_trade_no and deferred.lease_token is None
    assert deferred.next_check_at > now and deferred.check_count == attempt.check_count + 1
    assert (await ledger.order(first)).review_code is None
    now += timedelta(minutes=1)
    assert await t.orders.sweep() == 0
    now = deferred.next_check_at
    assert await t.orders.sweep() == 1
    again = await ledger.attempts.by_id(attempt.id)
    assert again.next_check_at > now and again.version > deferred.version
    driver.query.assert_awaited_once()
    ledger.settings = current
    now = again.next_check_at
    assert await t.orders.sweep() == 1
    assert (
        driver.query.await_count == 2
        and driver.query.await_args.args[0].binding.credential_ref == new.credential_ref
    )
    assert (await ledger.order(first)).state == "PAID"
    assert await t.count("receipts", "notices") == [2, 2]
    assert await t.dispatch() == 2
    driver.submit.assert_awaited_once()


@pytest.mark.parametrize("same", [True, False])
async def test_order_unique_collision_rechecks_original_key_after_rollback(
    trade, monkeypatch, same
):
    t = trade
    ledger = t.ledger
    app = await ledger.apps.by_code("DEMO")
    by_code = ledger.apps.by_code
    snapshot = asyncio.Event()
    committed = asyncio.Event()

    async def lock_after_commit(code, *, lock=False):
        if lock and not snapshot.is_set():
            # 第一个事务在申请应用锁前已有读视图，第二个事务先提交同键订单。
            assert await ledger.orders.by_business(app.id, t.create.request_key) is None
            snapshot.set()
            await committed.wait()
        return await by_code(code, lock=lock)

    async def winner():
        await snapshot.wait()
        row = await t.demo.create(t.create)
        committed.set()
        return row

    insert = AsyncMock(wraps=ledger.orders.insert)
    monkeypatch.setattr(ledger.orders, "insert", insert)
    monkeypatch.setattr(ledger.apps, "by_code", lock_after_commit)
    request = t.create if same else t.create.model_copy(update={"amount_fen": 99})
    replay, original = await race(t, t.demo.create(request), winner())
    assert insert.await_count == 2 and await t.count("orders", "demos") == [1, 1]
    assert replay == (original if same else Errors.KEY_CONFLICT)

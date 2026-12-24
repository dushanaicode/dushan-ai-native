"""独立回调与发送租约、原申请响应交错时的履约边界。"""

import asyncio
import os
import secrets
from datetime import timedelta

import pytest
import pytest_asyncio
from redis.asyncio import Redis

from fixtures.resource_ownership import owned_redis_database
from framework.starter_cache.public import CacheHandler
from module_pay.channel.contract import RefundFact
from module_pay.channel.mock.mock_channel import MockChannel
from module_pay.channel.transport import PayTransport
from module_pay.channel.wechat.wechat_channel import WechatChannel
from module_pay.config.pay_settings import PaySettings
from module_pay.config.wechat_settings import WechatSettings
from module_pay.dal.dataobject.pay_channel_do import PayChannelDO
from module_pay.definitions.enums.product_enum import Product

pytestmark = pytest.mark.parametrize("trade", ["mysql"], indirect=True)


async def _callback(t, fact):
    previous = t.job.capabilities
    t.job.capabilities = {"pay.notify.accept"}
    try:
        with t.db.scope(account_id="101"):
            assert t.ledger.claim.get() is None
            if isinstance(fact, RefundFact):
                return await t.receiver.accept_refund(fact)
            return await t.receiver.accept_payment(fact)
    finally:
        t.job.capabilities = previous


async def _sweep(t, *, refund):
    previous = t.job.capabilities
    t.job.capabilities = {"pay.refund.sync" if refund else "pay.order.sync"}
    try:
        return await (t.refunds if refund else t.orders).sweep()
    finally:
        t.job.capabilities = previous


@pytest_asyncio.fixture
async def redis_trade(trade, monkeypatch):
    with owned_redis_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"], db=0, purpose="pay_callback"
    ) as (resources, _, _):
        async with Redis(
            host="127.0.0.1", port=resources["redis_port"], db=0, decode_responses=True
        ) as client:
            channel = MockChannel()
            channel.cache = CacheHandler()
            monkeypatch.setattr(channel.cache, "get_client", lambda key: client)
            monkeypatch.setattr(trade.channel, "_exchange", channel._exchange)
            yield trade


@pytest.mark.parametrize(
    ("refund", "seconds"),
    [
        pytest.param(False, 0, id="payment_at_deadline"),
        pytest.param(False, 1, id="payment_after_deadline"),
        pytest.param(True, 0, id="refund_at_deadline"),
    ],
)
async def test_r4_01_callback_crosses_deadline(redis_trade, monkeypatch, refund, seconds):
    """渠道按原号存正常成功。差异回调在锁内越过截止秒，查证和派发都在其后。"""
    t = redis_trade
    ledger = t.ledger
    if seconds == 1:
        ledger.settings = PaySettings.model_validate(
            dict(ledger.settings, total_timeout_seconds=1.0, lease_seconds=3)
        )
    send = t.channel.refund if refund else t.channel.submit

    async def interrupted(request):
        await send(request)
        raise RuntimeError("accepted")

    if refund:
        body = await t.paid()
        monkeypatch.setattr(t.channel, "refund", interrupted)
        with pytest.raises(RuntimeError, match="accepted"):
            await t.demo.refund(body)
        (request,) = t.channel.refunds
        row = await ledger.refunds.by_out_refund_no(request.out_refund_no)
        fact = (await t.channel.query_refund(request)).model_copy(update={"amount_fen": 1})
    else:
        await t.new()
        monkeypatch.setattr(t.channel, "submit", interrupted)
        with t.member(), pytest.raises(RuntimeError, match="accepted"):
            await t.orders.submit(t.submit)
        (request,) = t.channel.submits
        row = await ledger.attempts.by_id(request.attempt_id)
        fact = (await t.channel.mark(request)).model_copy(
            update={"trade_no": "MSECOND", "amount_fen": 1}
        )
    assert fact.result == "SUCCESS" and row.state == "SENDING" and row.lease_token is not None
    deadline = row.lease_until
    now = deadline - timedelta(seconds=1)
    by_trade = ledger.receipts.by_trade

    def clock():
        nonlocal now
        current = now
        if refund:
            now = deadline
        return current

    async def cross_deadline(*args, **kwargs):
        nonlocal now
        result = await by_trade(*args, **kwargs)
        now = deadline + timedelta(seconds=seconds)
        return result

    with monkeypatch.context() as during:
        during.setattr(ledger, "now", clock)
        if not refund:
            during.setattr(ledger.receipts, "by_trade", cross_deadline)
        result = await _callback(t, fact)

    before = await ledger.order(t.order)
    monkeypatch.setattr(ledger, "now", lambda: deadline + timedelta(seconds=2))
    await _sweep(t, refund=refund)
    await t.dispatch()
    demo = await t.demo.get(t.id)
    replay = await _callback(t, fact)
    later = await t.demo.get(t.id)
    assert (result, before.review_code, demo.refunded if refund else demo.paid) == (
        "REJECTED" if refund else "COMMITTED",
        "FACT_MISMATCH",
        False,
    )
    final = await ledger.order(t.order)
    assert final.review_code == before.review_code
    if refund:
        assert replay == "REJECTED" and final.state == "REFUNDED"
        assert demo.paid and not later.refunded
        assert await t.count("refunds", "notices", "logs") == [1, 2, 1]
    else:
        assert replay == "DUPLICATE" and not later.paid
        (receipt,) = await ledger.receipts.for_attempt(row.id)
        assert (receipt.disposition, receipt.trade_no, receipt.amount_fen) == (
            "REVIEW",
            "MSECOND",
            1,
        )
        assert await t.count("notices", "logs") == [0, 0]


@pytest_asyncio.fixture
async def wechat(trade):
    ledger = trade.ledger
    cfg = WechatSettings(
        mode="dev",
        product="WX_NATIVE",
        merchant_no="123",
        gateway_app_id="TEST",
        credential_ref="TEST_WX",
        certificate_serial="01",
        merchant_certificate=secrets.token_hex(32),
        private_key=secrets.token_hex(32),
        api_v3_key=secrets.token_hex(16),
        platform_key_id="PUB_KEY_ID_1",
        platform_public_key=secrets.token_hex(32),
    )
    ledger.settings = PaySettings.model_validate(
        dict(
            ledger.settings,
            callback_origin="https://pay.example",
            credentials=(*ledger.settings.credentials, cfg),
        )
    )
    app = await ledger.apps.by_code("DEMO")
    async with trade.db.transaction():
        await ledger.channels.insert(
            PayChannelDO(
                app_id=app.id,
                status=1,
                product=cfg.product,
                merchant_no=cfg.merchant_no,
                gateway_app_id=cfg.gateway_app_id,
                credential_ref=cfg.credential_ref,
            )
        )
    wx = WechatChannel()
    wx.transport = PayTransport()
    wx.transport.settings = ledger.settings
    ledger.drivers.append(wx)
    return wx


@pytest.mark.parametrize(
    ("seconds", "reply_no", "signed"),
    [
        pytest.param(-1, "80001", True, id="live_same_id"),
        pytest.param(-1, "80002", True, id="live_different_id"),
        pytest.param(1, "80001", True, id="expired_same_id"),
        pytest.param(1, "80002", True, id="expired_different_id"),
        pytest.param(1, "80002", False, id="expired_unverified"),
    ],
)
async def test_r4_02_refund_sender_identity(trade, wechat, monkeypatch, seconds, reply_no, signed):
    """成功回调先提交，申请响应后返回，最后才允许派发。"""
    t = trade
    ledger = t.ledger
    accepted, resume = asyncio.Event(), asyncio.Event()
    submits, refunds, checks = [], [], []
    stamp = ledger.now().isoformat() + "Z"

    def refund_fact(request, *, notify, applied):
        binding = request.payment.binding
        data = dict(
            mchid=binding.merchant_no,
            appid=binding.gateway_app_id,
            transaction_id=request.trade_no,
            out_trade_no=request.payment.out_trade_no,
            out_refund_no=request.out_refund_no,
            refund_id="80001" if notify else reply_no,
            amount=dict(total=12345, refund=12345, currency="CNY"),
            status="PROCESSING",
            refund_status="SUCCESS",
            success_time=stamp,
        )
        return wechat._refund(binding, data, notify=notify, applied=applied)

    # 从验签后的字段开始，走渠道原有的支付和退款事实映射。
    async def call(request, path, payload, **kwargs):
        if path == "/v3/pay/transactions/native":
            submits.append(request)
            binding = request.binding
            data = dict(
                mchid=binding.merchant_no,
                appid=binding.gateway_app_id,
                trade_state="NOTPAY",
                out_trade_no=request.out_trade_no,
            )
            return wechat._payment(binding, data, notify=False), None
        if path == "/v3/refund/domestic/refunds":
            refunds.append(request)
            reply = refund_fact(request, notify=False, applied=True)
            assert reply.result == "PROCESSING" and "SIGNATURE" in reply.verified
            if not signed:
                reply = reply.model_copy(update={"verified": reply.verified - {"SIGNATURE"}})
            accepted.set()
            await resume.wait()
            return reply, None
        assert path == "/v3/refund/domestic/refunds/" + refunds[0].out_refund_no
        checks.append(request)
        return refund_fact(request, notify=False, applied=False), None

    monkeypatch.setattr(wechat, "_call", call)
    await t.new()
    with t.member():
        await t.orders.submit(t.submit.model_copy(update={"product": Product.WX_NATIVE}))
    (submit,) = submits
    payment = wechat._payment(
        submit.binding,
        dict(
            mchid=submit.binding.merchant_no,
            appid=submit.binding.gateway_app_id,
            transaction_id="123456789",
            trade_state="SUCCESS",
            out_trade_no=submit.out_trade_no,
            amount=dict(total=12345, currency="CNY"),
            success_time=stamp,
        ),
        notify=True,
    )
    assert await _callback(t, payment) == "COMMITTED"
    assert await t.dispatch() == 1
    body = await t.refund_body()

    async def original():
        with t.db.scope(account_id="101"):
            await t.demo.refund(body)

    async with asyncio.timeout(20), asyncio.TaskGroup() as tasks:
        tasks.create_task(original())
        await accepted.wait()
        (request,) = refunds
        row = await ledger.refunds.by_out_refund_no(request.out_refund_no)
        assert row.state == "SENDING" and row.lease_token is not None
        now = row.lease_until + timedelta(seconds=seconds)
        monkeypatch.setattr(ledger, "now", lambda: now)
        fact = refund_fact(request, notify=True, applied=False)
        assert await _callback(t, fact) == "COMMITTED"
        stored = await ledger.refunds.by_id(row.id)
        event = await ledger.notices.by_order_event(t.order, "REFUNDED")
        assert stored.state == "SUCCESS" and stored.channel_refund_no == "80001"
        assert event.refund_id == stored.id and event.state == "PENDING"
        resume.set()

    before = await ledger.order(t.order)
    now = row.lease_until + timedelta(seconds=2)
    assert await _sweep(t, refund=True) == 0
    assert await _callback(t, fact) == "DUPLICATE"
    current = await ledger.refunds.by_id(row.id)
    assert current.version == stored.version and current.refunded_at == stored.refunded_at
    assert current.state == "SUCCESS" and current.channel_refund_no == "80001"
    assert (await ledger.notices.by_order_event(t.order, "REFUNDED")).id == event.id
    assert len(refunds) == 1 and not checks
    await t.dispatch()
    demo = await t.demo.get(t.id)
    conflict = signed and reply_no != fact.channel_refund_no
    assert before.state == "REFUNDED"
    assert (before.review_code, demo.refunded) == (
        ("FACT_MISMATCH", False) if conflict else (None, True)
    )
    assert await t.count("refunds", "receipts", "notices", "logs") == [
        1,
        1,
        2,
        1 if conflict else 2,
    ]

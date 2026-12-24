"""只在本地传输边界注入故障，核对交易服务看到的已发送与未发送结论。"""

import base64
import json
import secrets
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qsl

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from test_recovery import fail_transaction

from framework.common.exception import ServiceException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from module_pay.channel.alipay.alipay_channel import AlipayChannel
from module_pay.channel.transport import PayTransport
from module_pay.channel.wechat.wechat_channel import WechatChannel
from module_pay.config.pay_settings import PaySettings
from module_pay.config.wechat_settings import WechatSettings
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.dal.dataobject.pay_channel_do import PayChannelDO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.enums.product_enum import Product


async def test_qc02_signing_slot_timeout_has_no_payment(trade, monkeypatch):
    await _signing_slot_timeout(trade, monkeypatch, None)


@pytest.mark.parametrize(
    "outcome", [TransactionOutcome.NOT_EXECUTED, TransactionOutcome.ROLLED_BACK]
)
async def test_r2_02_unsent_payment_writeback(trade, monkeypatch, outcome):
    await _signing_slot_timeout(trade, monkeypatch, outcome)


async def _signing_slot_timeout(t, monkeypatch, outcome):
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
    t.ledger.settings = PaySettings.model_validate(
        dict(
            t.ledger.settings,
            callback_origin="https://pay.example",
            credentials=(*t.ledger.settings.credentials, cfg),
            crypto_concurrency=1,
            total_timeout_seconds=0.1,
        )
    )
    app = await t.ledger.apps.by_code("DEMO")
    async with t.db.transaction():
        await t.ledger.channels.insert(
            PayChannelDO(
                app_id=app.id,
                status=1,
                product=cfg.product,
                merchant_no=cfg.merchant_no,
                gateway_app_id=cfg.gateway_app_id,
                credential_ref=cfg.credential_ref,
            )
        )
    channel = WechatChannel()
    t.ledger.drivers.append(channel)
    transport = channel.transport = PayTransport()
    transport.settings = t.ledger.settings
    await transport.start()
    try:
        # 此场景必须在获取签名槽时结束，不使用真实证书或签名材料。
        monkeypatch.setattr(channel, "_bound", Mock())
        network = AsyncMock(side_effect=AssertionError("unexpected payment"))
        monkeypatch.setattr(transport, "send", network)
        await t.new()
        if outcome is not None:
            fail_transaction(t.db, monkeypatch, outcome, skip=2)
        submit = AsyncMock(wraps=channel.submit)
        monkeypatch.setattr(channel, "submit", submit)
        async with transport._slots:
            with t.member():
                req = t.submit.model_copy(update={"product": Product.WX_NATIVE})
                result = await t.orders.submit(req)
                assert await t.orders.submit(req) == result
        network.assert_not_awaited()
        submit.assert_awaited_once()
        row = await t.ledger.attempts.by_id(int(result.attempt_id))
        assert result.attempt_state == row.state == "FAILED"
        assert row.last_code == "PROVIDER_UNAVAILABLE" and row.next_check_at is None
        assert row.lease_token is None and row.lease_until is None
        assert (await t.ledger.order(t.order)).state == "OPEN"
        with t.member():
            new = t.submit.model_copy(update={"request_key": "D" * 32, "version": result.version})
            assert (await t.orders.submit(new)).action == "MOCK"
    finally:
        await transport.close()


@pytest.mark.parametrize("phase", ["precheck", "sent", "mismatch"])
async def test_qc02_refund_precheck_and_send_timeout(trade, monkeypatch, phase):
    await _refund_timeout(trade, monkeypatch, phase, None)


@pytest.mark.parametrize(
    "outcome", [TransactionOutcome.NOT_EXECUTED, TransactionOutcome.ROLLED_BACK]
)
async def test_r2_02_unsent_refund_writeback(trade, monkeypatch, outcome):
    await _refund_timeout(trade, monkeypatch, "precheck", outcome)


async def _refund_timeout(t, monkeypatch, phase, outcome):
    driver = await t.second_channel()
    await t.new()
    with t.member():
        submitted = await t.orders.submit(t.submit.model_copy(update={"product": Product.ALI_PC}))
    payment = driver.submit.await_args.args[0]
    channel = AlipayChannel()
    transport = channel.transport = PayTransport()
    transport.settings = t.ledger.settings
    platform = rsa.generate_private_key(65537, 2048)
    credential = t.ledger.credential(Product.ALI_PC, payment.binding.credential_ref)
    channel._keys[credential.credential_ref] = (
        credential,
        rsa.generate_private_key(65537, 2048),
        platform.public_key(),
    )
    t.ledger.drivers = [channel, t.channel]
    calls = []

    def gateway(request):
        method = dict(parse_qsl(request.content.decode()))["method"]
        calls.append(method)
        if method != "alipay.trade.query" or len(calls) > 1 and phase == "precheck":
            raise httpx.ReadTimeout("controlled", request=request)
        data = dict(
            code="10000",
            trade_status="TRADE_SUCCESS",
            seller_id=payment.binding.merchant_no,
            app_id=payment.binding.gateway_app_id,
            trade_no="DIFFERENT" if len(calls) > 1 and phase == "mismatch" else "TRADE1",
            out_trade_no=payment.out_trade_no,
            total_amount="123.45",
            send_pay_date="2026-12-20 10:00:00",
        )
        signature = base64.b64encode(
            PayTransport.sign(platform, json.dumps(data).encode())
        ).decode()
        body = json.dumps({"alipay_trade_query_response": data, "sign": signature})
        return httpx.Response(200, content=body.encode())

    await transport.start()
    try:
        monkeypatch.setattr(transport.client, "_transport", httpx.MockTransport(gateway))
        await t.orders.sync(
            PayVersionReqVO(id=str(t.order), version=submitted.version), member=False, close=False
        )
        assert await t.dispatch() == 1
        body = await t.refund_body()
        if outcome is not None:
            fail_transaction(t.db, monkeypatch, outcome, skip=2)
        refund = await t.demo.refund(body)
        order = await t.ledger.order(t.order)
        row = await t.ledger.refunds.by_id(int(refund.id))
        assert calls[:2] == ["alipay.trade.query"] * 2
        assert row.lease_token is None and row.lease_until is None
        if phase == "precheck":
            assert calls == ["alipay.trade.query"] * 2
            assert (order.state, row.state, row.last_code) == (
                "PAID",
                "FAILED",
                "PROVIDER_UNAVAILABLE",
            )
            assert row.next_check_at is None
            assert refund.state == "FAILED" and await t.demo.refund(body) == refund
            if outcome is not None:
                # 同号重试没有建档事务，跳过领取后直接注入回写故障。
                fail_transaction(t.db, monkeypatch, outcome, skip=1)
            await t.refunds.retry("DEMO", int(refund.id), row.version)
            retried = await t.ledger.refunds.by_id(row.id)
            assert calls == ["alipay.trade.query"] * 3
            assert (await t.ledger.order(t.order)).state == "PAID"
            assert (
                retried.out_refund_no == row.out_refund_no
                and retried.state == "FAILED"
                and retried.next_check_at is None
            )
        else:
            assert (order.state, row.state) == ("REFUNDING", "UNKNOWN")
            assert row.next_check_at is not None
            if phase == "mismatch":
                assert calls == ["alipay.trade.query"] * 2
                assert row.last_code == order.review_code == "FACT_MISMATCH"
            else:
                assert calls[2:] == ["alipay.trade.refund"]
                assert row.last_code == "PROVIDER_UNAVAILABLE" and order.review_code is None
                await t.refunds.sync(row.id, row.version)
                assert calls[-1] == "alipay.trade.fastpay.refund.query"
                unresolved = await t.ledger.refunds.by_id(row.id)
                assert unresolved.state == "UNKNOWN" and unresolved.next_check_at is not None
                with pytest.raises(ServiceException) as exc:
                    await t.refunds.retry("DEMO", int(refund.id), unresolved.version)
                assert exc.value.error_code == Errors.RETRY_DENIED
    finally:
        await transport.close()


@pytest.mark.parametrize("operation", ["query", "close"])
async def test_qc02_read_failure_never_releases(trade, operation):
    t = trade
    driver = await t.second_channel()
    await t.new()
    with t.member():
        waiting = await t.orders.submit(t.submit.model_copy(update={"product": Product.ALI_PC}))
    failure = ServiceException(Errors.PROVIDER_UNAVAILABLE)
    if operation == "close":
        request = driver.submit.await_args.args[0]
        processing = await driver.submit.side_effect(request)
        driver.query = AsyncMock(return_value=processing.fact)
        driver.close = AsyncMock(side_effect=failure)
    else:
        driver.query = AsyncMock(side_effect=failure)
    await t.orders.sync(
        PayVersionReqVO(id=str(t.order), version=waiting.version),
        member=False,
        close=operation == "close",
    )
    driver.query.assert_awaited_once()
    if operation == "close":
        driver.close.assert_awaited_once()
    order = await t.ledger.order(t.order)
    row = await t.ledger.last(order)
    assert order.state == ("CLOSING" if operation == "close" else "OPEN")
    assert row.state == "UNKNOWN" and row.next_check_at is not None
    assert row.last_code == "PROVIDER_UNAVAILABLE" and row.lease_token is None

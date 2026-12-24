import asyncio
import base64
import json
import re
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import ValidationError

from framework.common.exception import ConfigurationException, ServiceException
from module_pay.channel.contract import NotifyRequest, RefundFact
from module_pay.config.pay_startup import PayStartup
from module_pay.config.wechat_settings import WechatSettings
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Codes

pytestmark = pytest.mark.unit


def payment():
    return dict(
        appid="wx1234567890123456",
        mchid="1900000109",
        out_trade_no="PAY123456",
        transaction_id="4200123456",
        trade_state="SUCCESS",
        trade_type="NATIVE",
        success_time="2026-12-20T18:01:02+08:00",
        amount=dict(total=12345, currency="CNY", payer_total=1),
    )


def refund():
    return dict(
        out_trade_no="PAY123456",
        transaction_id="4200123456",
        out_refund_no="R123456",
        refund_id="5000123456",
        status="SUCCESS",
        success_time="2026-12-20T18:03:00+08:00",
        amount=dict(refund=12345, total=12345, payer_refund=1, currency="CNY"),
    )


def signed_headers(keys, body, stamp):
    raw = f"{stamp}\nPlatformNonce\n".encode() + body + b"\n"
    signature = keys.platform.sign(raw, padding.PKCS1v15(), hashes.SHA256())
    return {
        "Wechatpay-Serial": "PUB_KEY_ID_123456",
        "Wechatpay-Nonce": "PlatformNonce",
        "Wechatpay-Timestamp": str(stamp),
        "Wechatpay-Signature": base64.b64encode(signature).decode(),
        "Content-Type": "application/json",
    }


def notification(keys, kind, stamp, *, bad_tag=False, algorithm="AEAD_AES_256_GCM", **changes):
    if kind == "PAYMENT":
        data = payment()
        event, original = "TRANSACTION.SUCCESS", "transaction"
    else:
        data = refund()
        data.update(mchid="1900000109", refund_status=data.pop("status"))
        del data["amount"]["currency"]
        event, original = "REFUND.SUCCESS", "refund"
    data.update(changes)
    nonce = b"0123456789ab"
    encrypted = AESGCM(keys.api.encode()).encrypt(
        nonce, json.dumps(data).encode(), original.encode()
    )
    if bad_tag:
        encrypted = encrypted[:-1] + bytes([encrypted[-1] ^ 1])
    resource = dict(
        algorithm=algorithm,
        original_type=original,
        associated_data=original,
        nonce=nonce.decode(),
        ciphertext=base64.b64encode(encrypted).decode(),
    )
    body = json.dumps(
        dict(
            id="EV1234",
            create_time="2026-12-20T18:03:03+08:00",
            summary="测试",
            event_type=event,
            resource_type="encrypt-resource",
            resource=resource,
        ),
        ensure_ascii=False,
        indent=1,
    ).encode()
    return body, signed_headers(keys, body, stamp)


def verify_merchant(request, keys, stamp):
    assert request.headers["User-Agent"].strip()
    assert request.url.scheme == "https" and request.url.host == "api.mch.weixin.qq.com"
    assert request.headers["Wechatpay-Serial"] == "PUB_KEY_ID_123456"
    auth = request.headers["Authorization"]
    assert auth.startswith("WECHATPAY2-SHA256-RSA2048 ")
    fields = dict(re.findall(r'([a-z_]+)="([^"]+)"', auth))
    signature = base64.b64decode(fields.pop("signature"), validate=True)
    assert fields == dict(
        mchid="1900000109", nonce_str="a" * 32, timestamp=str(stamp), serial_no="1234AB"
    )
    expected = (
        request.method.encode()
        + b"\n"
        + request.url.raw_path
        + b"\n"
        + str(stamp).encode()
        + b"\n"
        + b"a" * 32
        + b"\n"
        + request.content
        + b"\n"
    )
    keys.merchant.public_key().verify(signature, expected, padding.PKCS1v15(), hashes.SHA256())


async def test_gateway_and_both_callbacks(wx, keys, monkeypatch):
    paths = iter(
        [
            (
                "POST",
                "/v3/pay/transactions/native",
                {"code_url": "weixin://wxpay/bizpayurl?pr=TESTMARKER"},
            ),
            ("GET", "/v3/pay/transactions/out-trade-no/PAY123456?mchid=1900000109", payment()),
            ("POST", "/v3/pay/transactions/out-trade-no/PAY123456/close", None),
            ("POST", "/v3/refund/domestic/refunds", refund()),
            ("GET", "/v3/refund/domestic/refunds/R123456", refund()),
        ]
    )

    def gateway(request):
        method, path, response = next(paths)
        assert (request.method, request.url.raw_path) == (method, path.encode())
        verify_merchant(request, keys, wx.now)
        if method == "GET":
            assert request.content == b""
        elif path.endswith("native"):
            assert json.loads(request.content) == dict(
                appid="wx1234567890123456",
                mchid="1900000109",
                description="订单 A+100%",
                out_trade_no="PAY123456",
                amount={"total": 12345, "currency": "CNY"},
                time_expire="2026-12-20T10:15:00+00:00",
                notify_url="https://pay.example.com/admin-api/pay/notify/wechat/12/payment",
            )
        elif path.endswith("close"):
            assert json.loads(request.content) == {"mchid": "1900000109"}
        else:
            assert json.loads(request.content) == dict(
                transaction_id="4200123456",
                out_refund_no="R123456",
                amount={"refund": 12345, "total": 12345, "currency": "CNY"},
                notify_url="https://pay.example.com/admin-api/pay/notify/wechat/12/refund",
            )
        body = b"" if response is None else json.dumps(response, indent=2).encode()
        status = 204 if response is None else 200
        print(method, path.split("?")[0], status)
        return httpx.Response(status, headers=signed_headers(keys, body, wx.now), content=body)

    monkeypatch.setattr(wx.transport.client, "_transport", httpx.MockTransport(gateway))
    api = wx.channel
    submitted = await api.submit(wx.payment)
    assert submitted.payment_action.action == "QR" and submitted.fact.result == "PROCESSING"
    assert "TESTMARKER" not in repr(submitted) + submitted.model_dump_json()
    paid = await api.query(wx.payment)
    assert paid.occurred_at == datetime(2026, 12, 20, 10, 1, 2) and paid.amount_fen == 12345
    assert (await api.close(wx.payment)).result == "CLOSED"
    assert (await api.refund(wx.refund)).result == "PROCESSING"
    returned = await api.query_refund(wx.refund)
    assert (
        returned.occurred_at == datetime(2026, 12, 20, 10, 3)
        and returned.channel_refund_no == "5000123456"
    )
    assert list(paths) == []
    for kind, expected in (("PAYMENT", paid), ("REFUND", returned)):
        body, headers = notification(keys, kind, wx.now)
        notice = NotifyRequest(
            binding=wx.payment.binding, kind=kind, body=body, headers=httpx.Headers(headers).raw
        )
        fact = await api.parse_notify(notice)
        assert fact.result == expected.result == "SUCCESS"
        assert fact.model_dump(exclude={"verified"}) == expected.model_dump(exclude={"verified"})
        assert {"DECRYPTION", "SIGNATURE", "MERCHANT"} <= fact.verified
        assert ("CURRENCY" in fact.verified) == (kind == "PAYMENT")
        assert isinstance(fact, RefundFact) == (kind == "REFUND")
        assert await api.parse_notify(notice) == fact


@pytest.mark.parametrize(
    "fault",
    [
        "serial",
        "future",
        "past",
        "tamper",
        "duplicate",
        "algorithm",
        "tag",
        "merchant",
        "app",
        "currency",
        "zero",
        "state",
        "wrong_route",
        "bad_amount",
        "refund_no",
    ],
)
async def test_invalid_notification(wx, keys, fault):
    changes = {
        "serial": {},
        "past": {},
        "future": {},
        "duplicate": {},
        "tamper": {},
        "wrong_route": {},
        "tag": {"bad_tag": True},
        "algorithm": {"algorithm": "other"},
        "merchant": {"mchid": "0000"},
        "app": {"appid": "OTHER"},
        "currency": {"amount": {"total": 12345, "currency": "EUR"}},
        "zero": {"amount": {"total": 0, "currency": "CNY"}},
        "state": {"trade_state": "NOTPAY"},
        "bad_amount": {"amount": {"total": 12345, "refund": 12344}},
        "refund_no": {"refund_id": ""},
    }[fault]
    stamp = wx.now + (301 if fault == "future" else -301 if fault == "past" else 0)
    kind = "REFUND" if fault in ("bad_amount", "refund_no") else "PAYMENT"
    body, headers = notification(keys, kind, stamp, **changes)
    if fault == "serial":
        headers["Wechatpay-Serial"] = "1234AB"
    if fault == "tamper":
        body += b" "
    raw = httpx.Headers(headers).raw
    if fault == "duplicate":
        raw.append((b"WECHATPAY-Nonce", b"AnotherNonce"))
    if fault == "wrong_route":
        kind = "REFUND"
    with pytest.raises(ServiceException) as caught:
        await wx.channel.parse_notify(
            NotifyRequest(binding=wx.payment.binding, kind=kind, headers=raw, body=body)
        )
    assert caught.value.error_code in (Codes.PROTOCOL_INVALID, Codes.FACT_MISMATCH)
    assert caught.value.__context__ is None and caught.value.__cause__ is None


@pytest.mark.parametrize(
    "fault",
    [
        "serial",
        "tamper",
        "expired",
        "at_limit",
        "missing",
        "close_body",
        "amount",
        "currency",
        "trade",
        "other_refund",
        "other_trade",
        "wrong_total",
        "no_trade",
        "rejected",
    ],
)
async def test_signed_and_uncertain_responses(wx, keys, monkeypatch, fault):
    def gateway(request):
        data, status = payment(), 200
        if fault == "amount":
            data["amount"]["total"] = 888
        if fault == "currency":
            data["amount"]["currency"] = "USD"
        if fault == "trade":
            data["out_trade_no"] = "DIFFERENT"
        if fault in ("other_refund", "other_trade", "wrong_total"):
            data = refund()
            if fault == "other_refund":
                data["out_refund_no"] = "OTHER"
            if fault == "other_trade":
                data["transaction_id"] = "OTHER"
            if fault == "wrong_total":
                data["amount"]["total"] = 222
        if fault == "close_body":
            status = 204
        if fault == "no_trade":
            data, status = {"code": "ORDER_NOT_EXIST"}, 404
        if fault == "rejected":
            data, status = {"code": "PARAM_ERROR"}, 400
        body = json.dumps(data).encode()
        offset = 301 if fault == "expired" else -300 if fault == "at_limit" else 0
        headers = signed_headers(keys, body, wx.now + offset)
        if fault == "missing":
            del headers["Wechatpay-Signature"]
        if fault == "serial":
            headers["Wechatpay-Serial"] = "PUB_KEY_ID_000"
        if fault == "tamper":
            body += b"\n"
        return httpx.Response(status, headers=headers, content=body)

    monkeypatch.setattr(wx.transport.client, "_transport", httpx.MockTransport(gateway))
    if fault == "close_body":
        fact = await wx.channel.close(wx.payment)
    elif fault in ("other_refund", "other_trade", "wrong_total"):
        fact = await wx.channel.query_refund(wx.refund)
    elif fault == "rejected":
        result = await wx.channel.submit(wx.payment)
        assert result.fact.result == "REJECTED" and result.payment_action.action == "NONE"
        return
    else:
        fact = await wx.channel.query(wx.payment)
    if fault == "at_limit":
        assert fact.result == "SUCCESS"
    else:
        assert fact.result == "UNKNOWN"
        if fault in ("amount", "currency", "trade", "other_refund", "other_trade", "wrong_total"):
            assert fact.failure == "FACT_MISMATCH"


async def test_expiry_title_and_credentials(wx, keys, monkeypatch):
    with pytest.raises(ServiceException) as error:
        await wx.channel.submit(
            wx.payment.model_copy(update={"expires_at": datetime(2026, 12, 20, 10, 0, 59)})
        )
    assert error.value.error_code == Codes.ORDER_EXPIRED
    with pytest.raises(ValidationError):
        type(wx.payment).model_validate(dict(wx.payment.model_dump(), subject="中" * 128))
    monkeypatch.setattr("module_pay.channel.wechat.wechat_channel.datetime", datetime)
    startup = PayStartup()
    startup.settings = wx.transport.settings
    await startup.validate_material([wx.channel])
    for field, value in (
        ("certificate_serial", "ABCD"),
        ("merchant_no", "10001"),
        ("merchant_certificate", keys.certificate(until=datetime.now(UTC) - timedelta(hours=1))),
        ("merchant_certificate", keys.certificate(digital_signature=False)),
        ("private_key", "KEY_LEAK_MARKER"),
        (
            "private_key",
            keys.platform.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ).decode(),
        ),
        ("platform_public_key", "PUBLIC_LEAK_MARKER"),
    ):
        with pytest.raises(ConfigurationException) as caught:
            await wx.channel.validate_credentials(
                WechatSettings.model_validate({**keys.cfg, field: value})
            )
        assert "LEAK_MARKER" not in str(caught.value) and caught.value.__context__ is None
        assert caught.value.message_key == "pay.config.invalid"
    with pytest.raises(ValidationError):
        WechatSettings.model_validate(dict(keys.cfg, api_v3_key="bad"))


@pytest.mark.parametrize("action", ["submit", "refund", "close"])
async def test_wechat_queue_timeout_before_send(wx, monkeypatch, action):
    calls = []

    def gateway(request):
        calls.append(request.url.path)
        raise httpx.ReadTimeout("unexpected send")

    monkeypatch.setattr(wx.transport.client, "_transport", httpx.MockTransport(gateway))
    wx.transport.settings = wx.transport.settings.model_copy(update={"total_timeout_seconds": 0.05})
    async with wx.transport._slots:
        with pytest.raises(ServiceException) as caught:
            if action == "submit":
                await wx.channel.submit(wx.payment)
            elif action == "refund":
                await wx.channel.refund(wx.refund)
            else:
                await wx.channel.close(wx.payment)
    assert caught.value.error_code == Codes.PROVIDER_UNAVAILABLE
    assert calls == []


@pytest.mark.parametrize(
    ("action", "status", "code", "expected"),
    [
        ("refund", 403, "NOT_ENOUGH", "REJECTED"),
        ("refund", 403, "USER_ACCOUNT_ABNORMAL", "REJECTED"),
        ("refund", 400, "INVALID_REQUEST", "REJECTED"),
        ("submit", 400, "APPID_MCHID_NOT_MATCH", "REJECTED"),
        ("submit", 403, "NO_AUTH", "REJECTED"),
        ("submit", 403, "OUT_TRADE_NO_USED", "UNKNOWN"),
        ("submit", 400, "ORDER_PAID", "UNKNOWN"),
        ("submit", 403, "NOT_ENOUGH", "UNKNOWN"),
        ("refund", 500, "NOT_ENOUGH", "UNKNOWN"),
        ("refund", 403, "TAMPERED", "UNKNOWN"),
    ],
)
async def test_wechat_write_rejection(wx, keys, monkeypatch, action, status, code, expected):
    def gateway(request):
        body = json.dumps({"code": "NOT_ENOUGH" if code == "TAMPERED" else code}).encode()
        headers = signed_headers(keys, body, wx.now)
        if code == "TAMPERED":
            body += b" "
        return httpx.Response(status, content=body, headers=headers)

    monkeypatch.setattr(wx.transport.client, "_transport", httpx.MockTransport(gateway))
    if action == "submit":
        result = await wx.channel.submit(wx.payment)
        assert result.payment_action.action == "NONE"
        fact = result.fact
    else:
        fact = await wx.channel.refund(wx.refund)
    assert fact.result == expected
    if expected == "REJECTED":
        assert fact.failure == "PROVIDER_REJECTED" and fact.verified == {"SIGNATURE"}
    else:
        assert fact.failure != "PROVIDER_REJECTED"


@pytest.mark.parametrize(
    ("state", "amount", "expected"),
    [
        ("CLOSED", None, "CLOSED"),
        ("CLOSED", {"total": 12345}, "CLOSED"),
        ("CLOSED", {"currency": "CNY"}, "CLOSED"),
        ("NOTPAY", None, "PROCESSING"),
        ("NOTPAY", {"total": 12345}, "PROCESSING"),
        ("NOTPAY", {"currency": "CNY"}, "PROCESSING"),
        ("NOTPAY", {"total": 12344}, "FACT_MISMATCH"),
        ("CLOSED", {"currency": "USD"}, "FACT_MISMATCH"),
        ("SUCCESS", {"total": 12345}, "PROTOCOL_INVALID"),
        ("SUCCESS", {"currency": "CNY"}, "PROTOCOL_INVALID"),
    ],
)
async def test_wechat_amount_evidence(wx, keys, monkeypatch, state, amount, expected):
    data = payment()
    data["trade_state"] = state
    if state != "SUCCESS":
        del data["transaction_id"], data["success_time"]
    if amount is None:
        del data["amount"]
    else:
        data["amount"] = amount
    body = json.dumps(data).encode()

    def gateway(request):
        return httpx.Response(200, content=body, headers=signed_headers(keys, body, wx.now))

    monkeypatch.setattr(wx.transport.client, "_transport", httpx.MockTransport(gateway))
    fact = await wx.channel.query(wx.payment)
    if expected in ("FACT_MISMATCH", "PROTOCOL_INVALID"):
        assert fact.result == "UNKNOWN" and fact.failure == expected
    else:
        assert fact.result == expected
        has_total = amount is not None and "total" in amount
        has_currency = amount is not None and "currency" in amount
        assert fact.amount_fen == (12345 if has_total else None)
        assert fact.currency == ("CNY" if has_currency else None)
        assert ("AMOUNT" in fact.verified) == has_total
        assert ("CURRENCY" in fact.verified) == has_currency


@pytest.mark.parametrize("stage", ["signed", "response", "waiting"])
async def test_native_minute_cutoff(wx, keys, monkeypatch, stage):
    now = datetime.fromtimestamp(wx.now, UTC)
    order = wx.payment.model_copy(
        update={"expires_at": now.replace(tzinfo=None) + timedelta(seconds=61)}
    )
    if stage == "waiting":
        now += timedelta(milliseconds=900)

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return now.astimezone(tz)

    monkeypatch.setattr("module_pay.channel.wechat.wechat_channel.datetime", Clock)
    build = wx.channel._message

    def signed(*args):
        nonlocal now
        message = build(*args)
        if stage == "signed":
            now += timedelta(seconds=2)
        return message

    calls = []

    async def gateway(request):
        nonlocal now
        calls.append(request.url.path)
        if stage == "waiting":
            await asyncio.sleep(0.35)
            pytest.fail("payment budget exhausted")
        if stage == "response":
            now += timedelta(seconds=2)
        body = b'{"code_url":"weixin://test"}'
        return httpx.Response(200, content=body, headers=signed_headers(keys, body, wx.now))

    monkeypatch.setattr(wx.channel, "_message", signed)
    monkeypatch.setattr(wx.transport.client, "_transport", httpx.MockTransport(gateway))
    if stage == "signed":
        with pytest.raises(ServiceException) as caught:
            await wx.channel.submit(order)
        assert caught.value.error_code == Codes.ORDER_EXPIRED
        assert calls == []
    else:
        result = await wx.channel.submit(order)
        assert calls == ["/v3/pay/transactions/native"]
        assert result.payment_action.action == "NONE" and result.payment_action.payload is None
        assert result.fact.result == "UNKNOWN" and result.fact.out_trade_no == order.out_trade_no


async def test_wechat_callback_length(wx, settings, monkeypatch):
    monkeypatch.setattr("module_pay.channel.wechat.wechat_channel.datetime", datetime)
    prefix = "https://" + ("a" * 55 + ".") * 3
    origin = prefix + "b" * (199 - len(prefix))
    assert len(origin + "/admin-api/pay/notify/wechat/9223372036854775807/payment") == 255
    assert len(origin + "bb/admin-api/pay/notify/wechat/9223372036854775807/refund") == 256
    startup = PayStartup()
    for suffix in ("", "b", "bbb"):
        startup.settings = type(wx.transport.settings).model_validate(
            dict(settings, callback_origin=origin + suffix)
        )
        wx.transport.settings = startup.settings
        if not suffix:
            await startup.validate_material([wx.channel])
        else:
            with pytest.raises(ConfigurationException) as error:
                await startup.validate_material([wx.channel])
            assert error.value.format_args == ["config.models.pay.callback_origin"]

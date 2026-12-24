import base64
import json
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from pydantic import ValidationError

from framework.common.exception import ConfigurationException, ServiceException
from module_pay.channel.alipay.alipay_channel import AlipayChannel
from module_pay.channel.contract import (
    Binding,
    NotifyRequest,
    PaymentAction,
    PaymentRequest,
    RefundFact,
    RefundRequest,
)
from module_pay.channel.transport import PayTransport
from module_pay.config.alipay_settings import AlipaySettings
from module_pay.config.pay_settings import PaySettings
from module_pay.config.pay_startup import PayStartup
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Codes

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def pair():
    return rsa.generate_private_key(65537, 2048), rsa.generate_private_key(65537, 2048)


@pytest_asyncio.fixture
async def ali(pair, monkeypatch):
    merchant, platform = pair
    cfg = dict(
        product="ALI_PC",
        mode="dev",
        sandbox=False,
        credential_ref="ali-test",
        merchant_no="2088123456789012",
        gateway_app_id="2026122000000001",
        private_key=merchant.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode(),
        platform_public_key=platform.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode(),
    )
    config = json.loads(
        (Path(__file__).parents[1] / "contracts/local-config.json").read_text("utf-8")
    )
    config.update(mock_enabled=False, credentials=[cfg], callback_origin="https://pay.example.com")
    shared = PayTransport()
    shared.settings = PaySettings.model_validate(config)
    await shared.start()
    try:
        channel = AlipayChannel()
        channel.transport = shared
        await channel.validate_credentials(shared.settings.credentials[0])

        class FixedTime(datetime):
            @classmethod
            def now(cls, tz):
                return datetime(2026, 12, 20, 10, 0, 0, tzinfo=UTC).astimezone(tz)

        monkeypatch.setattr("module_pay.channel.alipay.alipay_channel.datetime", FixedTime)
        order = PaymentRequest(
            binding=Binding(
                channel_id=13,
                app_id=1,
                product="ALI_PC",
                credential_ref="ali-test",
                merchant_no=cfg["merchant_no"],
                gateway_app_id=cfg["gateway_app_id"],
            ),
            attempt_id=1,
            out_trade_no="ALI123456",
            subject="中文 A+B 100% %2B",
            amount_fen=12345,
            currency="CNY",
            expires_at=datetime(2026, 12, 20, 10, 15, 0),
        )
        refund = RefundRequest(
            payment=order, trade_no="202612200001", out_refund_no="R123456", amount_fen=12345
        )
        yield SimpleNamespace(
            cfg=cfg,
            merchant=merchant,
            platform=platform,
            order=order,
            refund=refund,
            channel=channel,
            shared=shared,
        )
    finally:
        await shared.close()


def verify_request(ali, form, method):
    args = parse_qsl(form, keep_blank_values=True, strict_parsing=True, errors="strict")
    fields = dict(args)
    assert len(fields) == len(args)
    signature = base64.b64decode(fields.pop("sign"), validate=True)
    text = "&".join(k + "=" + v for k, v in sorted(fields.items()))
    ali.merchant.public_key().verify(signature, text.encode(), padding.PKCS1v15(), hashes.SHA256())
    business = json.loads(fields.pop("biz_content"))
    if method == "alipay.trade.page.pay":
        assert fields.pop("notify_url") == "https://pay.example.com/admin-api/pay/notify/alipay/13"
    assert fields == dict(
        method=method,
        app_id="2026122000000001",
        sign_type="RSA2",
        charset="utf-8",
        format="JSON",
        timestamp="2026-12-20 18:00:00",
        version="1.0",
    )
    assert business["out_trade_no"] == "ALI123456"
    return business


def paid():
    return dict(
        code="10000",
        trade_no="202612200001",
        out_trade_no="ALI123456",
        trade_status="TRADE_SUCCESS",
        send_pay_date="2026-12-20 18:01:00",
        total_amount="123.45",
        buyer_pay_amount="1.23",
    )


def queried():
    return dict(
        code="10000",
        trade_no="202612200001",
        out_trade_no="ALI123456",
        out_request_no="R123456",
        refund_status="REFUND_SUCCESS",
        total_amount="123.45",
        refund_amount="123.45",
        gmt_refund_pay="2026-12-20 18:04:00",
    )


def envelope(ali, method, data, *, fault=None):
    # 平台以保留转义、成员顺序和空白的独立字节签名。签名在成员之前。
    name = json.dumps(method.replace(".", "_") + "_response").encode()
    fragment = json.dumps(dict(msg='中文 "}, sign"', **data), ensure_ascii=False, indent=2).encode()
    fragment = fragment.replace("中文".encode(), rb"\u4e2d\u6587")
    sig = base64.b64encode(ali.platform.sign(fragment, padding.PKCS1v15(), hashes.SHA256()))
    if fault == "tamper":
        fragment = fragment.replace(b"{", b"{ ", 1)
    if fault == "wrong_method":
        name = b'"alipay_other_response"'
    member = name + b" : " + fragment
    if fault == "duplicate":
        member += b"," + member
    if fault == "nested":
        member = name + b':{"extra":{' + member + b"}}"
    if fault == "extra":
        member += b',"error_response":{}'
    return httpx.Response(200, content=b'{"sign":"' + sig + b'",\n' + member + b" }")


def notification(ali, **changes):
    fields = dict(
        app_id="2026122000000001",
        seller_id="2088123456789012",
        notify_type="trade_status_sync",
        notify_id="N12",
        trade_no="202612200001",
        out_trade_no="ALI123456",
        total_amount="123.45",
        trade_status="TRADE_SUCCESS",
        gmt_payment="2026-12-20 18:01:00",
        subject="中文 A+B 100% %2B",
        charset="utf-8",
        optional="",
    )
    fields.update(changes)
    text = "&".join(f"{key}={fields[key]}" for key in sorted(fields) if fields[key])
    signature = ali.platform.sign(text.encode(), padding.PKCS1v15(), hashes.SHA256())
    body = urlencode(dict(fields, sign=base64.b64encode(signature), sign_type="RSA2")).encode()
    return NotifyRequest(binding=ali.order.binding, kind="PAYMENT", body=body, headers=())


@pytest.mark.parametrize(
    "fen,yuan", [(1, "0.01"), (10, "0.10"), (12345, "123.45"), (9_999_999_999, "99999999.99")]
)
async def test_page_full_url(ali, fen, yuan):
    submitted = await ali.channel.submit(ali.order.model_copy(update={"amount_fen": fen}))
    assert submitted.fact.result == "PROCESSING" and submitted.fact.verified == frozenset()
    assert submitted.payment_action.action == "URL"
    payload = submitted.payment_action.payload
    assert payload not in repr(submitted) and "sign=" not in submitted.model_dump_json()
    parts = urlsplit(payload)
    assert (parts.scheme, parts.netloc, parts.path, parts.fragment) == (
        "https",
        "openapi.alipay.com",
        "/gateway.do",
        "",
    )
    assert "%2B" in parts.query and "%252B" in parts.query
    data = verify_request(ali, parts.query, "alipay.trade.page.pay")
    assert data == dict(
        subject="中文 A+B 100% %2B",
        out_trade_no="ALI123456",
        total_amount=yuan,
        time_expire="2026-12-20 18:15:00",
        product_code="FAST_INSTANT_TRADE_PAY",
    )
    print("GET /gateway.do alipay.trade.page.pay SIGNED", fen)


async def test_gateway_and_notify(ali, monkeypatch):
    methods = iter(
        [
            ("query", paid()),
            ("close", dict(code="10000", out_trade_no="ALI123456", trade_no="202612200001")),
            ("query", paid()),
            (
                "refund",
                dict(
                    code="10000",
                    trade_no="202612200001",
                    out_trade_no="ALI123456",
                    refund_fee="123.45",
                    fund_change="Y",
                ),
            ),
            ("fastpay.refund.query", queried()),
        ]
    )

    def gateway(request):
        short, data = next(methods)
        method = "alipay.trade." + short
        assert (
            request.method == "POST" and str(request.url) == "https://openapi.alipay.com/gateway.do"
        )
        assert request.headers["Content-Type"].startswith("application/x-www-form-urlencoded")
        biz = verify_request(ali, request.content.decode(), method)
        if short == "refund":
            assert biz == dict(
                refund_amount="123.45", out_request_no="R123456", out_trade_no="ALI123456"
            )
        if short == "fastpay.refund.query":
            assert biz == dict(
                out_request_no="R123456", out_trade_no="ALI123456", query_options=["gmt_refund_pay"]
            )
        print("POST /gateway.do", method, 200)
        return envelope(ali, method, data)

    monkeypatch.setattr(ali.shared.client, "_transport", httpx.MockTransport(gateway))
    fact = await ali.channel.query(ali.order)
    assert (
        fact.result == "SUCCESS"
        and fact.amount_fen == 12345
        and fact.occurred_at == datetime(2026, 12, 20, 10, 1)
    )
    assert "MERCHANT" not in fact.verified and "CURRENCY" not in fact.verified
    assert (await ali.channel.close(ali.order)).result == "CLOSED"
    assert (await ali.channel.refund(ali.refund)).result == "PROCESSING"
    returned = await ali.channel.query_refund(ali.refund)
    assert (
        returned.result == "SUCCESS"
        and returned.original_amount_fen == returned.amount_fen == 12345
    )
    assert (
        returned.occurred_at == datetime(2026, 12, 20, 10, 4) and returned.channel_refund_no is None
    )
    assert list(methods) == []
    for state, result in (
        ("TRADE_FINISHED", "SUCCESS"),
        ("TRADE_SUCCESS", "SUCCESS"),
        ("TRADE_CLOSED", "CLOSED"),
        ("WAIT_BUYER_PAY", "PROCESSING"),
    ):
        notice = notification(ali, trade_status=state)
        accepted = await ali.channel.parse_notify(notice)
        assert accepted.result == result and not isinstance(accepted, RefundFact)
        assert {"MERCHANT", "APP", "SIGNATURE"} <= accepted.verified
        if result == "SUCCESS":
            assert accepted.model_dump(exclude={"verified"}) == fact.model_dump(
                exclude={"verified"}
            )


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate",
        "wrong_method",
        "extra",
        "tamper",
        "nested",
        "amount",
        "app",
        "trade",
        "currency",
        "not_found",
        "no_signature",
        "time",
    ],
)
async def test_untrusted_or_unconfirmed(ali, monkeypatch, fault):
    def gateway(request):
        data = paid()
        if fault == "amount":
            data["total_amount"] = "1.00"
        if fault == "app":
            data["app_id"] = "wrong"
        if fault == "trade":
            data["out_trade_no"] = "OTHER12"
        if fault == "currency":
            data["trans_currency"] = "USD"
        if fault == "not_found":
            data = dict(code="40004", sub_code="ACQ.TRADE_NOT_EXIST")
        if fault == "no_signature":
            return httpx.Response(200, json={"alipay_trade_query_response": data})
        if fault == "time":
            del data["send_pay_date"]
        return envelope(ali, "alipay.trade.query", data, fault=fault)

    monkeypatch.setattr(ali.shared.client, "_transport", httpx.MockTransport(gateway))
    fact = await ali.channel.query(ali.order)
    assert fact.result == "UNKNOWN" and fact.trade_no is None
    if fault in ("amount", "app", "trade", "currency"):
        assert fact.failure == "FACT_MISMATCH"


async def test_refund_confirmation(ali, monkeypatch):
    trade = paid()
    sync = dict(
        code="10000",
        fund_change="N",
        trade_no="202612200001",
        out_trade_no="ALI123456",
        refund_fee="123.45",
        gmt_refund_pay="2026-12-20 18:04:00",
    )
    query = queried()
    calls = []

    def gateway(request):
        method = dict(parse_qsl(request.content.decode()))["method"]
        calls.append(method)
        return envelope(
            ali,
            method,
            {
                "alipay.trade.query": trade,
                "alipay.trade.refund": sync,
                "alipay.trade.fastpay.refund.query": query,
            }[method],
        )

    monkeypatch.setattr(ali.shared.client, "_transport", httpx.MockTransport(gateway))
    assert (await ali.channel.refund(ali.refund)).result == "UNKNOWN"
    sync["fund_change"] = "Y"
    assert (await ali.channel.refund(ali.refund)).result == "SUCCESS"
    assert calls.count("alipay.trade.refund") == 2
    calls.clear()
    reasons = []
    monkeypatch.setattr(
        "module_pay.channel.alipay.alipay_channel.logger", SimpleNamespace(warning=reasons.append)
    )
    trade["trade_status"] = "TRADE_FINISHED"
    finished = await ali.channel.refund(ali.refund)
    assert calls == ["alipay.trade.query"]
    assert isinstance(finished, RefundFact)
    assert finished.result == "REJECTED" and finished.failure == "PROVIDER_REJECTED"
    assert reasons == ["pay.refund NOT_REFUNDABLE"]
    assert finished.verified == {"SIGNATURE"}
    assert finished.out_trade_no == ali.order.out_trade_no
    assert finished.out_refund_no == ali.refund.out_refund_no
    for changes in (
        dict(refund_status="TRADE_CLOSED"),
        dict(out_request_no="WRONG"),
        dict(total_amount="999.01"),
        dict(refund_amount="0.01"),
        dict(trade_no="OTHER"),
        dict(out_trade_no="OTHER"),
        dict(refund_currency="EUR"),
    ):
        query = dict(queried(), **changes)
        assert (await ali.channel.query_refund(ali.refund)).result == "UNKNOWN"
    query = queried()
    del query["refund_status"]
    assert (await ali.channel.query_refund(ali.refund)).result == "UNKNOWN"


async def test_malformed_and_wrong_notify(ali):
    valid = notification(ali)
    failures = [
        valid.body + suffix
        for suffix in (b"&sign=duplicate", b"&%61pp_id=another", b"&k=%xx", b"&k=%ff")
    ]
    failures += [
        valid.body.replace(b"+", b"%2B"),
        valid.body.replace(b"RSA2", b"RSA"),
        b"out_trade_no=ALI123456",
    ]
    for change in (
        dict(seller_id="OTHER"),
        dict(app_id="OTHER"),
        dict(trade_status="INVALID"),
        dict(charset="gbk"),
        dict(notify_type="return"),
        dict(notify_id=""),
        dict(gmt_payment=""),
        dict(trans_currency="USD"),
    ):
        failures.append(notification(ali, **change).body)
    for body in failures:
        with pytest.raises(ServiceException) as error:
            await ali.channel.parse_notify(valid.model_copy(update={"body": body}))
        assert error.value.__context__ is None and error.value.__cause__ is None
    with pytest.raises(ServiceException):
        await ali.channel.parse_notify(valid.model_copy(update={"kind": "REFUND"}))


@pytest.mark.parametrize(
    "value",
    ["0", "0.00", "1.234", "1e1", "-1.00", "100000000.00", " 1.00", "1.", "NaN", "", 1, True, 1.23],
)
def test_strict_amount(value):
    with pytest.raises(ValueError):
        AlipayChannel._fen(value)
    if type(value) is not int:
        with pytest.raises(ValueError):
            AlipayChannel._yuan(value)


@pytest.mark.parametrize(
    "bad",
    [
        "http://openapi.alipay.com/gateway.do",
        "https://evil.example/gateway.do",
        "https://api.openapi.alipay.com/gateway.do",
        "https://openapi.alipay.com:443/gateway.do",
        "https://user@openapi.alipay.com/gateway.do",
        "https://openapi.alipay.com/gateway.do/",
        "https://openapi.alipay.com.evil.example/gateway.do",
    ],
)
def test_forbidden_gateway(bad):
    with pytest.raises(ValidationError):
        PaymentAction(
            product="ALI_PC",
            attempt_id=1,
            action="URL",
            payload=bad + "?method=alipay.trade.page.pay&sign_type=RSA2&sign=test",
        )


async def test_credential_use(ali):
    for field, value in (
        ("private_key", secrets.token_hex(24)),
        ("platform_public_key", "MARKER"),
        (
            "platform_public_key",
            ali.merchant.public_key()
            .public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            .decode(),
        ),
    ):
        with pytest.raises(ConfigurationException) as error:
            await ali.channel.validate_credentials(
                AlipaySettings.model_validate({**ali.cfg, field: value})
            )
        assert value not in str(error.value) and error.value.__context__ is None
    bad_time = ali.order.model_copy(
        update={"expires_at": ali.order.expires_at - timedelta(hours=1)}
    )
    with pytest.raises(ServiceException) as error:
        await ali.channel.submit(bad_time)
    assert error.value.error_code == Codes.ORDER_EXPIRED
    await ali.channel.validate_credentials(
        AlipaySettings.model_validate(dict(ali.cfg, sandbox=True))
    )
    with pytest.raises(ServiceException) as error:
        await ali.channel.submit(ali.order)
    assert error.value.error_code == Codes.ENVIRONMENT_DENIED


@pytest.mark.parametrize(
    ("phase", "expected"),
    [
        ("query", Codes.PROVIDER_UNAVAILABLE),
        ("query_failed", Codes.PROVIDER_UNAVAILABLE),
        ("mismatch", Codes.FACT_MISMATCH),
        ("invalid", Codes.PROTOCOL_INVALID),
        ("sign", Codes.PROVIDER_UNAVAILABLE),
        ("sent", None),
    ],
)
async def test_alipay_refund_send_boundary(ali, monkeypatch, phase, expected):
    calls = []

    def gateway(request):
        method = dict(parse_qsl(request.content.decode()))["method"]
        calls.append(method)
        if phase == "query" or method == "alipay.trade.refund":
            raise httpx.ReadTimeout("unavailable", request=request)
        data = paid()
        if phase == "query_failed":
            data = {"code": "40004", "sub_code": "ACQ.SYSTEM_ERROR"}
        if phase == "mismatch":
            data["trade_no"] = "DIFFERENT"
        if phase == "invalid":
            del data["trade_no"]
        return envelope(ali, method, data)

    make_form = ali.channel._form

    def sign(keys, method, biz, url):
        if phase == "sign" and method == "alipay.trade.refund":
            raise TimeoutError
        return make_form(keys, method, biz, url)

    monkeypatch.setattr(ali.channel, "_form", sign)
    monkeypatch.setattr(ali.shared.client, "_transport", httpx.MockTransport(gateway))
    if phase == "sent":
        fact = await ali.channel.refund(ali.refund)
        assert fact.result == "UNKNOWN" and fact.failure == "PROVIDER_UNAVAILABLE"
        assert calls == ["alipay.trade.query", "alipay.trade.refund"]
    else:
        with pytest.raises(ServiceException) as error:
            await ali.channel.refund(ali.refund)
        assert error.value.error_code == expected and error.value.__context__ is None
        assert calls == ["alipay.trade.query"]


@pytest.mark.parametrize(
    ("code", "sub_code", "expected"),
    [
        ("40004", "ACQ.SELLER_BALANCE_NOT_ENOUGH", "REJECTED"),
        ("40004", "ACQ.TRADE_HAS_FINISHED", "REJECTED"),
        ("40004", "ACQ.SYSTEM_ERROR", "UNKNOWN"),
        ("40004", "ACQ.REASON_TRADE_REFUND_FEE_ERR", "UNKNOWN"),
        ("40004", "ACQ.TRADE_HAS_CLOSE", "UNKNOWN"),
        ("40004", "ACQ.DUPLICATE_REQUEST", "UNKNOWN"),
        ("20000", "ACQ.SELLER_BALANCE_NOT_ENOUGH", "UNKNOWN"),
    ],
)
async def test_alipay_refund_sub_code(ali, monkeypatch, code, sub_code, expected):
    def gateway(request):
        method = dict(parse_qsl(request.content.decode()))["method"]
        if method == "alipay.trade.query":
            return envelope(ali, method, paid())
        assert method == "alipay.trade.refund"
        return envelope(ali, method, dict(code=code, sub_code=sub_code))

    monkeypatch.setattr(ali.shared.client, "_transport", httpx.MockTransport(gateway))
    fact = await ali.channel.refund(ali.refund)
    assert fact.result == expected
    if expected == "REJECTED":
        assert fact.failure == "PROVIDER_REJECTED" and fact.verified == {"SIGNATURE"}


@pytest.mark.parametrize(
    ("method", "changes", "expected"),
    [
        ("query", {}, "PROCESSING"),
        ("close", {}, "CLOSED"),
        ("query", {"trade_no": None}, "PROCESSING"),
        ("close", {"trade_no": None}, "CLOSED"),
        ("query", {"trade_status": "TRADE_SUCCESS"}, "UNKNOWN"),
        ("query", {"out_trade_no": "ALI999999"}, "UNKNOWN"),
        ("close", {"out_trade_no": "ALI999999"}, "UNKNOWN"),
        ("query", {"trade_no": "bad value"}, "UNKNOWN"),
        ("close", {"trade_no": ""}, "UNKNOWN"),
    ],
)
async def test_optional_trade_number(ali, monkeypatch, method, changes, expected):
    data = dict(code="10000", out_trade_no="ALI123456")
    if method == "query":
        data.update(
            trade_status="WAIT_BUYER_PAY",
            total_amount="123.45",
            send_pay_date="2026-12-20 18:01:00",
        )
    data.update(changes)

    def gateway(request):
        return envelope(ali, "alipay.trade." + method, data)

    monkeypatch.setattr(ali.shared.client, "_transport", httpx.MockTransport(gateway))
    fact = (
        await ali.channel.query(ali.order)
        if method == "query"
        else await ali.channel.close(ali.order)
    )
    assert fact.result == expected and fact.trade_no is None and "TRADE" not in fact.verified


async def test_alipay_callback_length(ali):
    prefix = "https://" + ("a" * 55 + ".") * 3
    origin = prefix + "b" * (208 - len(prefix))
    assert len(origin + "/admin-api/pay/notify/alipay/9223372036854775807") == 256
    startup = PayStartup()
    for suffix in ("", "b"):
        startup.settings = ali.shared.settings.model_copy(
            update={"callback_origin": origin + suffix}
        )
        ali.shared.settings = startup.settings
        if not suffix:
            await startup.validate_material([ali.channel])
        else:
            with pytest.raises(ConfigurationException) as error:
                await startup.validate_material([ali.channel])
            assert error.value.format_args == ["config.models.pay.callback_origin"]

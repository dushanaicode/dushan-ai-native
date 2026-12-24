import json
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from module_pay.channel.contract import Binding, PaymentRequest, RefundRequest
from module_pay.channel.transport import PayTransport
from module_pay.channel.wechat.wechat_channel import WechatChannel
from module_pay.config.pay_settings import PaySettings


@pytest.fixture(scope="module")
def keys():
    merchant = rsa.generate_private_key(65537, 2048)
    platform = rsa.generate_private_key(65537, 2048)
    api = secrets.token_hex(16)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "1900000109")])
    now = datetime.now(UTC)

    def certificate(*, until=now + timedelta(days=2), digital_signature=True):
        return (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(merchant.public_key())
            .serial_number(0x1234AB)
            .not_valid_before(now - timedelta(days=2))
            .not_valid_after(until)
            .add_extension(
                x509.KeyUsage(
                    digital_signature, False, True, False, False, False, False, False, False
                ),
                critical=True,
            )
            .sign(merchant, hashes.SHA256())
            .public_bytes(serialization.Encoding.PEM)
            .decode()
        )

    cfg = dict(
        mode="dev",
        product="WX_NATIVE",
        credential_ref="wx-test",
        merchant_no="1900000109",
        gateway_app_id="wx1234567890123456",
        certificate_serial="1234AB",
        merchant_certificate=certificate(),
        private_key=merchant.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode(),
        api_v3_key=api,
        platform_key_id="PUB_KEY_ID_123456",
        platform_public_key=platform.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode(),
    )
    return SimpleNamespace(
        merchant=merchant, platform=platform, api=api, cfg=cfg, certificate=certificate
    )


@pytest.fixture
def settings(keys):
    config = json.loads(
        (Path(__file__).parents[1] / "contracts/local-config.json").read_text("utf-8")
    )
    config.update(
        mock_enabled=False,
        credentials=[keys.cfg],
        crypto_concurrency=1,
        callback_origin="https://pay.example.com",
    )
    return config


@pytest_asyncio.fixture
async def wx(settings, monkeypatch):
    transport = PayTransport()
    transport.settings = PaySettings.model_validate(settings)
    await transport.start()
    try:
        channel = WechatChannel()
        channel.transport = transport
        await channel.validate_credentials(transport.settings.credentials[0])
        # 使用固定的交易时间和签名时钟，不覆盖进程内其他模块。
        now = datetime(2026, 12, 20, 10, 0, 0, tzinfo=UTC)

        class FixedTime(datetime):
            @classmethod
            def now(cls, tz):
                return now.astimezone(tz)

        module = "module_pay.channel.wechat.wechat_channel"
        monkeypatch.setattr(module + ".time", SimpleNamespace(time=lambda: now.timestamp()))
        monkeypatch.setattr(module + ".secrets", SimpleNamespace(token_hex=lambda n: "a" * (2 * n)))
        monkeypatch.setattr(module + ".datetime", FixedTime)
        payment = PaymentRequest(
            binding=Binding(
                channel_id=12,
                app_id=1,
                product="WX_NATIVE",
                merchant_no="1900000109",
                gateway_app_id="wx1234567890123456",
                credential_ref="wx-test",
            ),
            attempt_id=21,
            out_trade_no="PAY123456",
            subject="订单 A+100%",
            amount_fen=12345,
            currency="CNY",
            expires_at=datetime(2026, 12, 20, 10, 15),
        )
        refund = RefundRequest(
            payment=payment, trade_no="4200123456", out_refund_no="R123456", amount_fen=12345
        )
        yield SimpleNamespace(
            channel=channel,
            transport=transport,
            payment=payment,
            refund=refund,
            now=int(now.timestamp()),
        )
    finally:
        await transport.close()

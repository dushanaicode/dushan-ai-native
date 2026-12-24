import base64
import json
import re
import secrets
import time
from asyncio import get_running_loop, timeout
from datetime import UTC, datetime, timedelta

import httpx
from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from framework.common.exception import ServiceException
from framework.starter_di.public import Inject, service
from module_pay.channel.contract import (
    Binding,
    NotifyRequest,
    PayChannel,
    PaymentAction,
    PaymentFact,
    PaymentRequest,
    RefundFact,
    RefundRequest,
    SubmitResult,
)
from module_pay.channel.transport import Headers, PayTransport
from module_pay.config.alipay_settings import AlipaySettings
from module_pay.config.credential_validator import CredentialValidator
from module_pay.config.pay_startup import PayStartup
from module_pay.config.wechat_settings import WechatSettings
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Codes
from module_pay.definitions.enums.action_enum import Action
from module_pay.definitions.enums.channel_result_enum import ChannelResult
from module_pay.definitions.enums.product_enum import Product

type Keys = tuple[WechatSettings, rsa.RSAPrivateKey, rsa.RSAPublicKey, AESGCM]

_NATIVE = "/v3/pay/transactions/native"
_REFUND = "/v3/refund/domestic/refunds"
# 仅在原体验签后识别确切的操作、状态和业务码。重复、已付和不存在均须按原号核实。
_REJECTIONS = {
    (_NATIVE, 400): {"PARAM_ERROR", "APPID_MCHID_NOT_MATCH", "INVALID_REQUEST", "MCH_NOT_EXISTS"},
    (_NATIVE, 403): {"NO_AUTH"},
    (_REFUND, 400): {"PARAM_ERROR", "INVALID_REQUEST"},
    (_REFUND, 403): {"NOT_ENOUGH", "USER_ACCOUNT_ABNORMAL"},
    (_REFUND, 404): {"MCH_NOT_EXISTS"},
}


@service(providers=[PayChannel, CredentialValidator])
class WechatChannel(PayChannel, CredentialValidator):
    product = Product.WX_NATIVE
    transport: PayTransport = Inject()

    def __init__(self) -> None:
        self._keys: dict[str, Keys] = {}

    async def validate_credentials(self, credential: WechatSettings | AlipaySettings) -> None:
        if not isinstance(credential, WechatSettings):
            PayStartup.invalid("config.models.pay.credentials.product")
        if (
            len(self._notify_url(PayTransport.MAX_CHANNEL_ID, "payment")) > 255
            or len(self._notify_url(PayTransport.MAX_CHANNEL_ID, "refund")) > 256
        ):
            PayStartup.invalid("config.models.pay.callback_origin")
        self._keys[credential.credential_ref] = await self.transport.crypto(self._load, credential)

    @staticmethod
    def _load(cfg: WechatSettings) -> Keys:
        private, platform = PayTransport.rsa_keys(cfg)
        path = f"config.models.pay.credentials.{cfg.credential_ref}"
        try:
            cert = x509.load_pem_x509_certificate(
                cfg.merchant_certificate.get_secret_value().encode()
            )
            now = datetime.now(UTC)
            names = cert.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)
            if (
                len(names) != 1
                or names[0].value != cfg.merchant_no
                or not cert.not_valid_before_utc <= now <= cert.not_valid_after_utc
                or any(
                    isinstance(ext.value, x509.KeyUsage) and not ext.value.digital_signature
                    for ext in cert.extensions
                )
            ):
                raise ValueError
            if format(cert.serial_number, "X") != cfg.certificate_serial:
                PayStartup.invalid(f"{path}.certificate_serial")
            if cert.public_key() != private.public_key():
                PayStartup.invalid(f"{path}.private_key")
            return cfg, private, platform, AESGCM(cfg.api_v3_key.get_secret_value().encode())
        except (ValueError, UnsupportedAlgorithm, x509.DuplicateExtension):
            field = f"{path}.merchant_certificate"
        PayStartup.invalid(field)

    def _bound(self, binding: Binding) -> Keys:
        if binding.credential_ref not in self._keys:
            raise ServiceException(Codes.BINDING_INVALID)
        keys = self._keys[binding.credential_ref]
        self.transport.check_binding(binding, keys[0])
        return keys

    async def submit(self, request: PaymentRequest) -> SubmitResult:
        expires = request.expires_at.replace(tzinfo=UTC, microsecond=0)
        cutoff = expires - timedelta(minutes=1)
        if datetime.now(UTC) >= cutoff:
            raise ServiceException(Codes.ORDER_EXPIRED)
        binding = request.binding
        fact, url = await self._call(
            request,
            _NATIVE,
            {
                "appid": binding.gateway_app_id,
                "mchid": binding.merchant_no,
                "out_trade_no": request.out_trade_no,
                "description": request.subject,
                "time_expire": expires.isoformat(),
                "notify_url": self._notify_url(binding.channel_id, "payment"),
                "amount": {"total": request.amount_fen, "currency": request.currency},
            },
            cutoff=cutoff,
        )
        if url is not None and datetime.now(UTC) >= cutoff:
            fact, url = self.transport.unknown(request, "PROVIDER_UNAVAILABLE"), None
        return SubmitResult(
            fact=fact,
            payment_action=PaymentAction(
                product=self.product,
                attempt_id=request.attempt_id,
                action=Action.QR if url is not None else Action.NONE,
                payload=url,
            ),
        )

    def _notify_url(self, channel_id: int, kind: str) -> str:
        return f"{self.transport.settings.callback_origin}/admin-api/pay/notify/wechat/{channel_id}/{kind}"

    async def query(self, request: PaymentRequest) -> PaymentFact:
        path = f"/v3/pay/transactions/out-trade-no/{request.out_trade_no}?mchid={request.binding.merchant_no}"
        fact, _ = await self._call(request, path, None)
        return fact

    async def close(self, request: PaymentRequest) -> PaymentFact:
        path = f"/v3/pay/transactions/out-trade-no/{request.out_trade_no}/close"
        fact, _ = await self._call(request, path, {"mchid": request.binding.merchant_no})
        return fact

    async def refund(self, request: RefundRequest) -> RefundFact:
        payment = request.payment
        fact, _ = await self._call(
            request,
            _REFUND,
            {
                "transaction_id": request.trade_no,
                "out_refund_no": request.out_refund_no,
                "notify_url": self._notify_url(payment.binding.channel_id, "refund"),
                "amount": {
                    "refund": request.amount_fen,
                    "total": payment.amount_fen,
                    "currency": payment.currency,
                },
            },
        )
        return fact

    async def query_refund(self, request: RefundRequest) -> RefundFact:
        fact, _ = await self._call(
            request, f"/v3/refund/domestic/refunds/{request.out_refund_no}", None
        )
        return fact

    async def _call(
        self,
        request: PaymentRequest | RefundRequest,
        path: str,
        payload: dict | None,
        *,
        cutoff: datetime | None = None,
    ) -> tuple[PaymentFact | RefundFact, str | None]:
        binding = request.payment.binding if isinstance(request, RefundRequest) else request.binding
        keys = self._bound(binding)
        # 仅 Native 下单需要预留平台最短一分钟。签名排队也消耗这段预算。
        limit = self.transport.settings.total_timeout_seconds
        if cutoff is not None:
            limit = min(limit, (cutoff - datetime.now(UTC)).total_seconds())
        sent = False
        try:
            async with timeout(limit) as deadline:
                message = await self.transport.crypto(self._message, keys, path, payload)
                if cutoff is not None:
                    remaining = (cutoff - datetime.now(UTC)).total_seconds()
                    if remaining <= 0:
                        raise ServiceException(Codes.ORDER_EXPIRED)
                    deadline.reschedule(min(deadline.when(), get_running_loop().time() + remaining))
                sent = True
                status, headers, body = await self.transport.send(message)
                return await self.transport.crypto(
                    self._response, keys, request, path, status, headers, body
                )
        except TimeoutError:
            if sent:
                return self.transport.unknown(request, "PROVIDER_UNAVAILABLE"), None
        except ServiceException as error:
            if not sent:
                raise
            return self.transport.unknown(request, self.transport.failure(error)), None
        if cutoff is not None and datetime.now(UTC) >= cutoff:
            raise ServiceException(Codes.ORDER_EXPIRED)
        raise ServiceException(Codes.PROVIDER_UNAVAILABLE)

    @staticmethod
    def _message(keys: Keys, path: str, payload: dict | None) -> httpx.Request:
        cfg, private, _, _ = keys
        method = "GET" if payload is None else "POST"
        body = (
            b""
            if payload is None
            else json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        )
        message = httpx.Request(
            method,
            "https://api.mch.weixin.qq.com" + path,
            content=body,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Wechatpay-Serial": cfg.platform_key_id,
            },
        )
        stamp = str(int(time.time()))
        nonce = secrets.token_hex(16)
        signed = b"\n".join(
            (method.encode(), message.url.raw_path, stamp.encode(), nonce.encode(), body, b"")
        )
        signature = base64.b64encode(PayTransport.sign(private, signed)).decode()
        message.headers["Authorization"] = (
            f'WECHATPAY2-SHA256-RSA2048 mchid="{cfg.merchant_no}",nonce_str="{nonce}",'
            f'timestamp="{stamp}",serial_no="{cfg.certificate_serial}",signature="{signature}"'
        )
        return message

    @staticmethod
    def _verify(keys: Keys, headers: Headers, body: bytes) -> None:
        cfg, _, platform, _ = keys
        fields = PayTransport.unique(
            [(k.lower(), v) for k, v in headers if k.lower().startswith(b"wechatpay-")]
        )
        stamp = fields[b"wechatpay-timestamp"]
        nonce = fields[b"wechatpay-nonce"]
        if (
            fields[b"wechatpay-serial"] != cfg.platform_key_id.encode()
            or not stamp.isdigit()
            or abs(int(time.time()) - int(stamp)) > 300
            or not re.fullmatch(rb"[\x21-\x7e]{1,32}", nonce)
            or (
                b"wechatpay-signature-type" in fields
                and fields[b"wechatpay-signature-type"] != b"WECHATPAY2-SHA256-RSA2048"
            )
        ):
            raise ValueError
        PayTransport.verify(
            platform,
            base64.b64decode(fields[b"wechatpay-signature"], validate=True),
            b"\n".join((stamp, nonce, body, b"")),
        )

    @classmethod
    def _response(
        cls,
        keys: Keys,
        request: PaymentRequest | RefundRequest,
        path: str,
        status: int,
        headers: Headers,
        body: bytes,
    ) -> tuple[PaymentFact, str | None]:
        cls._verify(keys, headers, body)
        if (path, status) in _REJECTIONS and PayTransport.decode(body)["code"] in _REJECTIONS[
            path, status
        ]:
            return PayTransport.rejected(request), None
        if isinstance(request, PaymentRequest) and (path.endswith("/close") or path == _NATIVE):
            close = path.endswith("/close")
            if (close and (status != 204 or body)) or (not close and status != 200):
                raise ValueError
            url = None if close else PayTransport.decode(body)["code_url"]
            if not close and (not isinstance(url, str) or not url.strip() or not url.isprintable()):
                raise ValueError
            return PaymentFact(
                binding=request.binding,
                out_trade_no=request.out_trade_no,
                trade_no=None,
                amount_fen=None,
                currency=None,
                occurred_at=None,
                result=ChannelResult.CLOSED if close else ChannelResult.PROCESSING,
                verified={"SIGNATURE"},
                failure=None,
            ), url
        if status != 200:
            raise ValueError
        data = PayTransport.decode(body)
        if isinstance(request, RefundRequest):
            fact = cls._refund(request.payment.binding, data, notify=False, applied=path == _REFUND)
            if (
                fact.out_trade_no != request.payment.out_trade_no
                or fact.trade_no != request.trade_no
                or fact.out_refund_no != request.out_refund_no
                or fact.original_amount_fen != request.payment.amount_fen
                or fact.amount_fen != request.amount_fen
            ):
                raise ServiceException(Codes.FACT_MISMATCH)
        else:
            fact = cls._payment(request.binding, data, notify=False)
            if fact.out_trade_no != request.out_trade_no or (
                fact.amount_fen is not None and fact.amount_fen != request.amount_fen
            ):
                raise ServiceException(Codes.FACT_MISMATCH)
        return fact, None

    @staticmethod
    def _utc(value: str) -> datetime:
        if not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(Z|[+-][0-9]{2}:[0-9]{2})", value
        ):
            raise ValueError
        return datetime.fromisoformat(value).astimezone(UTC).replace(tzinfo=None)

    @classmethod
    def _payment(cls, binding: Binding, data: dict, *, notify: bool) -> PaymentFact:
        if (
            data["mchid"] != binding.merchant_no
            or data["appid"] != binding.gateway_app_id
            or ("trade_type" in data and data["trade_type"] != "NATIVE")
        ):
            raise ServiceException(Codes.FACT_MISMATCH)
        evidence = {"SIGNATURE", "MERCHANT", "APP"}
        state = data["trade_state"]
        if notify:
            evidence.add("DECRYPTION")
            if state != "SUCCESS":
                raise ValueError
        result = {
            "SUCCESS": ChannelResult.SUCCESS,
            "NOTPAY": ChannelResult.PROCESSING,
            "USERPAYING": ChannelResult.PROCESSING,
            "CLOSED": ChannelResult.CLOSED,
            "REFUND": ChannelResult.UNKNOWN,
        }[state]
        # 未支付查单可能没有流水和金额，不能以请求值填补。
        trade = data.get("transaction_id")
        if trade is not None:
            evidence.add("TRADE")
        total = currency = paid = None
        if "amount" in data:
            amount = data["amount"]
            if not isinstance(amount, dict):
                raise ValueError
            if "total" in amount:
                total = amount["total"]
                if type(total) is not int:
                    raise ValueError
                evidence.add("AMOUNT")
            if "currency" in amount:
                currency = amount["currency"]
                if currency != "CNY":
                    raise ServiceException(Codes.FACT_MISMATCH)
                evidence.add("CURRENCY")
        if result == ChannelResult.SUCCESS:
            paid = cls._utc(data["success_time"])
        return PaymentFact(
            binding=binding,
            out_trade_no=data["out_trade_no"],
            trade_no=trade,
            amount_fen=total,
            currency=currency,
            occurred_at=paid,
            result=result,
            verified=evidence,
            failure=None,
        )

    @classmethod
    def _refund(cls, binding: Binding, data: dict, *, notify: bool, applied: bool) -> RefundFact:
        evidence = {"SIGNATURE", "TRADE", "AMOUNT", "ORIGINAL_AMOUNT", "REFUND"}
        if notify:
            evidence.add("DECRYPTION")
        if notify or "mchid" in data:
            if data["mchid"] != binding.merchant_no:
                raise ServiceException(Codes.FACT_MISMATCH)
            evidence.add("MERCHANT")
        if "appid" in data:
            if data["appid"] != binding.gateway_app_id:
                raise ServiceException(Codes.FACT_MISMATCH)
            evidence.add("APP")
        if data["refund_id"] is None or data["transaction_id"] is None:
            raise ValueError
        amount = data["amount"]
        if not notify or "currency" in amount:
            if amount["currency"] != "CNY":
                raise ServiceException(Codes.FACT_MISMATCH)
            evidence.add("CURRENCY")
        if type(amount["total"]) is not int or type(amount["refund"]) is not int:
            raise ValueError
        if amount["total"] != amount["refund"]:
            raise ServiceException(Codes.FACT_MISMATCH)
        state = data["refund_status" if notify else "status"]
        result = {
            "SUCCESS": ChannelResult.SUCCESS,
            "PROCESSING": ChannelResult.PROCESSING,
            "CLOSED": ChannelResult.CLOSED,
            "ABNORMAL": ChannelResult.UNKNOWN,
        }[state]
        # 申请只表示受理。通知无币种时沿用境内产品的 CNY 约束，不声明已验证币种。
        if applied:
            result = ChannelResult.PROCESSING
        return RefundFact(
            binding=binding,
            out_trade_no=data["out_trade_no"],
            trade_no=data["transaction_id"],
            out_refund_no=data["out_refund_no"],
            channel_refund_no=data["refund_id"],
            original_amount_fen=amount["total"],
            amount_fen=amount["refund"],
            currency="CNY",
            occurred_at=cls._utc(data["success_time"]) if result == ChannelResult.SUCCESS else None,
            result=result,
            verified=evidence,
            failure=None,
        )

    async def parse_notify(self, request: NotifyRequest) -> PaymentFact | RefundFact:
        return await self.transport.crypto(self._notify, self._bound(request.binding), request)

    @classmethod
    def _notify(cls, keys: Keys, request: NotifyRequest) -> PaymentFact | RefundFact:
        cls._verify(keys, request.headers, request.body)
        envelope = PayTransport.decode(request.body)
        resource = envelope["resource"]
        payment = request.kind == "PAYMENT"
        if (
            not isinstance(envelope["id"], str)
            or not envelope["id"].strip()
            or envelope["resource_type"] != "encrypt-resource"
            or resource["algorithm"] != "AEAD_AES_256_GCM"
            or resource["original_type"] != ("transaction" if payment else "refund")
        ):
            raise ValueError
        cls._utc(envelope["create_time"])
        # 附加数据是协议选填项，可为空串。
        aad = None
        if "associated_data" in resource:
            if not isinstance(resource["associated_data"], str):
                raise ValueError
            aad = resource["associated_data"].encode()
        nonce = resource["nonce"]
        if not isinstance(nonce, str) or len(nonce) > (16 if payment else 32):
            raise ValueError
        data = PayTransport.decode(
            keys[3].decrypt(
                nonce.encode(), base64.b64decode(resource["ciphertext"], validate=True), aad
            )
        )
        event = envelope["event_type"]
        if payment and event == "TRANSACTION.SUCCESS":
            return cls._payment(request.binding, data, notify=True)
        if (
            not payment
            and event in ("REFUND.SUCCESS", "REFUND.CLOSED", "REFUND.ABNORMAL")
            and event == f"REFUND.{data['refund_status']}"
        ):
            return cls._refund(request.binding, data, notify=True, applied=False)
        raise ValueError

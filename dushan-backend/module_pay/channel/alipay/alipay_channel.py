import base64
import json
import re
from asyncio import timeout
from datetime import UTC, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode

import httpx
from cryptography.hazmat.primitives.asymmetric import rsa
from loguru import logger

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
from module_pay.channel.transport import PayTransport
from module_pay.config.alipay_settings import AlipaySettings
from module_pay.config.credential_validator import CredentialValidator
from module_pay.config.pay_startup import PayStartup
from module_pay.config.wechat_settings import WechatSettings
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Codes
from module_pay.definitions.enums.action_enum import Action
from module_pay.definitions.enums.channel_result_enum import ChannelResult
from module_pay.definitions.enums.product_enum import Product

type Keys = tuple[AlipaySettings, rsa.RSAPrivateKey, rsa.RSAPublicKey]
_GATEWAY = "https://openapi.alipay.com/gateway.do"
_CST = timezone(timedelta(hours=8))
_FORMAT = "%Y-%m-%d %H:%M:%S"


@service(providers=[PayChannel, CredentialValidator])
class AlipayChannel(PayChannel, CredentialValidator):
    product = Product.ALI_PC
    transport: PayTransport = Inject()

    def __init__(self) -> None:
        self._keys: dict[str, Keys] = {}

    async def validate_credentials(self, credential: WechatSettings | AlipaySettings) -> None:
        if not isinstance(credential, AlipaySettings):
            PayStartup.invalid("config.models.pay.credentials.product")
        if len(self._notify_url(PayTransport.MAX_CHANNEL_ID)) > 256:
            PayStartup.invalid("config.models.pay.callback_origin")
        private, platform = await self.transport.crypto(self.transport.rsa_keys, credential)
        self._keys[credential.credential_ref] = credential, private, platform

    def _bound(self, binding: Binding) -> Keys:
        if binding.credential_ref not in self._keys:
            raise ServiceException(Codes.BINDING_INVALID)
        keys = self._keys[binding.credential_ref]
        self.transport.check_binding(binding, keys[0])
        if keys[0].sandbox:
            raise ServiceException(Codes.ENVIRONMENT_DENIED)
        return keys

    @staticmethod
    def _fen(value: str) -> int:
        if not isinstance(value, str) or not re.fullmatch(
            r"(0|[1-9][0-9]{0,7})(\.[0-9]{1,2})?", value
        ):
            raise ValueError
        integer, _, fraction = value.partition(".")
        fen = int(integer) * 100 + int(fraction.ljust(2, "0"))
        if not 1 <= fen <= 9_999_999_999:
            raise ValueError
        return fen

    @classmethod
    def _yuan(cls, fen: int) -> str:
        if type(fen) is not int:
            raise ValueError
        value = f"{fen // 100}.{fen % 100:02}"
        if cls._fen(value) != fen:
            raise ValueError
        return value

    @staticmethod
    def _utc(value: str) -> datetime:
        local = datetime.strptime(value, _FORMAT)
        if local.strftime(_FORMAT) != value:
            raise ValueError
        return local.replace(tzinfo=_CST).astimezone(UTC).replace(tzinfo=None)

    @staticmethod
    def _canonical(params: dict[str, str]) -> bytes:
        return "&".join(f"{k}={v}" for k, v in sorted(params.items()) if v != "").encode()

    @classmethod
    def _form(cls, keys: Keys, method: str, biz: dict, notify_url: str | None) -> str:
        cfg, private, _ = keys
        params = {
            "app_id": cfg.gateway_app_id,
            "method": method,
            "format": "JSON",
            "charset": "utf-8",
            "sign_type": "RSA2",
            "timestamp": datetime.now(_CST).strftime(_FORMAT),
            "version": "1.0",
            "biz_content": json.dumps(biz, ensure_ascii=False, separators=(",", ":")),
        }
        if notify_url is not None:
            params["notify_url"] = notify_url
        params["sign"] = base64.b64encode(
            PayTransport.sign(private, cls._canonical(params))
        ).decode()
        return urlencode(params)

    def _notify_url(self, channel_id: int) -> str:
        return f"{self.transport.settings.callback_origin}/admin-api/pay/notify/alipay/{channel_id}"

    async def submit(self, request: PaymentRequest) -> SubmitResult:
        keys = self._bound(request.binding)
        expires = request.expires_at.replace(tzinfo=UTC, microsecond=0)
        if expires < datetime.now(UTC) + timedelta(minutes=1):
            raise ServiceException(Codes.ORDER_EXPIRED)
        if re.search(r"[/=&\x00-\x1f]", request.subject):
            raise ServiceException(Codes.PROTOCOL_INVALID)
        notify_url = self._notify_url(request.binding.channel_id)
        form = await self.transport.crypto(
            self._form,
            keys,
            "alipay.trade.page.pay",
            {
                "product_code": "FAST_INSTANT_TRADE_PAY",
                "subject": request.subject,
                "total_amount": self._yuan(request.amount_fen),
                "out_trade_no": request.out_trade_no,
                "time_expire": expires.astimezone(_CST).strftime(_FORMAT),
            },
            notify_url,
        )
        return SubmitResult(
            fact=PaymentFact(
                binding=request.binding,
                out_trade_no=request.out_trade_no,
                trade_no=None,
                amount_fen=None,
                currency=None,
                occurred_at=None,
                result=ChannelResult.PROCESSING,
                verified=frozenset(),
                failure=None,
            ),
            payment_action=PaymentAction(
                product=self.product,
                attempt_id=request.attempt_id,
                action=Action.URL,
                payload=f"{_GATEWAY}?{form}",
            ),
        )

    async def query(self, request: PaymentRequest) -> PaymentFact:
        return await self._call(request, "alipay.trade.query")

    async def close(self, request: PaymentRequest) -> PaymentFact:
        return await self._call(request, "alipay.trade.close")

    async def refund(self, request: RefundRequest) -> RefundFact:
        return await self._call(request, "alipay.trade.refund")

    async def query_refund(self, request: RefundRequest) -> RefundFact:
        return await self._call(request, "alipay.trade.fastpay.refund.query")

    async def _prepare(self, keys: Keys, method: str, biz: dict) -> httpx.Request:
        form = await self.transport.crypto(self._form, keys, method, biz, None)
        return httpx.Request(
            "POST",
            _GATEWAY,
            content=form.encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
        )

    async def _post(self, keys: Keys, method: str, message: httpx.Request) -> dict:
        status, _, body = await self.transport.send(message)
        if status != 200:
            raise ServiceException(Codes.PROVIDER_UNAVAILABLE)
        return await self.transport.crypto(self._response, keys, method, body)

    @staticmethod
    def _response(keys: Keys, method: str, body: bytes) -> dict:
        member = method.replace(".", "_") + "_response"
        envelope = PayTransport.decode(body)
        if set(envelope) != {member, "sign"} or not isinstance(envelope[member], dict):
            raise ValueError
        # 完整文档已做语法和重复键检查。只沿顶层成员边界定位，保留空白和转义。
        text = body.decode()
        decoder = json.JSONDecoder()
        pos = text.index("{") + 1
        while True:
            pos = re.compile(r"\s*").match(text, pos).end()
            key, pos = decoder.raw_decode(text, pos)
            start = re.compile(r"\s*:\s*").match(text, pos).end()
            _, pos = decoder.raw_decode(text, start)
            if key == member:
                break
            pos = text.index(",", pos) + 1
        PayTransport.verify(
            keys[2], base64.b64decode(envelope["sign"], validate=True), text[start:pos].encode()
        )
        return envelope[member]

    async def _call(
        self, request: PaymentRequest | RefundRequest, method: str
    ) -> PaymentFact | RefundFact:
        payment = request.payment if isinstance(request, RefundRequest) else request
        keys = self._bound(payment.binding)
        biz: dict[str, str | list[str]] = {"out_trade_no": payment.out_trade_no}
        # 只计算调用方要求的操作，退款前的只读查单不代表已发送退款。
        sent = False
        try:
            async with timeout(self.transport.settings.total_timeout_seconds):
                original = None
                if isinstance(request, RefundRequest):
                    if method == "alipay.trade.refund":
                        # 已结束的交易仍是收款成功。退款前重新核实可退状态和原额。
                        query = await self._prepare(keys, "alipay.trade.query", biz)
                        trade = await self._post(keys, "alipay.trade.query", query)
                        if trade["code"] != "10000":
                            raise ServiceException(Codes.PROVIDER_UNAVAILABLE)
                        original = self._payment(payment.binding, trade, payment)
                        if (
                            original.result != ChannelResult.SUCCESS
                            or original.trade_no != request.trade_no
                        ):
                            raise ServiceException(Codes.FACT_MISMATCH)
                        if trade["trade_status"] == "TRADE_FINISHED":
                            # 已验签且原交易匹配。明确不可退，避免交易层将异常转为待查。
                            logger.warning("pay.refund NOT_REFUNDABLE")
                            return self.transport.rejected(request)
                        biz["refund_amount"] = self._yuan(request.amount_fen)
                    else:
                        biz["query_options"] = ["gmt_refund_pay"]
                    biz["out_request_no"] = request.out_refund_no
                message = await self._prepare(keys, method, biz)
                sent = True
                data = await self._post(keys, method, message)
                if data["code"] != "10000":
                    # 40004 还涵盖系统错误及重复请求。缺少明确子码时继续查原号。
                    if method == "alipay.trade.refund" and (
                        data["code"] in ("40001", "40002", "40006")
                        or (
                            data["code"] == "40004"
                            and data.get("sub_code")
                            in ("ACQ.SELLER_BALANCE_NOT_ENOUGH", "ACQ.TRADE_HAS_FINISHED")
                        )
                    ):
                        return self.transport.rejected(request)
                    return self.transport.unknown(request, "PROVIDER_UNAVAILABLE")
                if data["out_trade_no"] != payment.out_trade_no:
                    raise ServiceException(Codes.FACT_MISMATCH)
                if isinstance(request, RefundRequest):
                    return self._refund(request, data, original)
                if method == "alipay.trade.close":
                    evidence = self._identity(payment.binding, data, notify=False)
                    return PaymentFact(
                        binding=payment.binding,
                        out_trade_no=data["out_trade_no"],
                        trade_no=data.get("trade_no"),
                        amount_fen=None,
                        currency=None,
                        occurred_at=None,
                        result=ChannelResult.CLOSED,
                        verified=evidence,
                        failure=None,
                    )
                return self._payment(payment.binding, data, payment)
        except TimeoutError:
            failure = ServiceException(Codes.PROVIDER_UNAVAILABLE)
        except (ValueError, TypeError, KeyError, OverflowError):
            failure = ServiceException(Codes.PROTOCOL_INVALID)
        except ServiceException as error:
            if not sent:
                raise
            failure = error
        if not sent:
            raise failure
        return self.transport.unknown(request, self.transport.failure(failure))

    @staticmethod
    def _identity(binding: Binding, data: dict, *, notify: bool) -> set[str]:
        evidence = {"SIGNATURE"}
        # 交易号生成前，待付款查询和关单可以只回显商户外单号。
        if data.get("trade_no") is not None:
            evidence.add("TRADE")
        for key, expected, tag in (
            ("app_id", binding.gateway_app_id, "APP"),
            ("seller_id", binding.merchant_no, "MERCHANT"),
        ):
            if notify or key in data:
                if data[key] != expected:
                    raise ServiceException(Codes.FACT_MISMATCH)
                evidence.add(tag)
        # 境内电脑支付按人民币计价，未回传交易币种不增加币种证据。
        for key in ("trans_currency", "refund_currency", "currency"):
            if key in data:
                if data[key] != "CNY":
                    raise ServiceException(Codes.FACT_MISMATCH)
                evidence.add("CURRENCY")
        return evidence

    @classmethod
    def _payment(cls, binding: Binding, data: dict, payment: PaymentRequest | None) -> PaymentFact:
        notify = payment is None
        evidence = cls._identity(binding, data, notify=notify)
        result = {
            "TRADE_SUCCESS": ChannelResult.SUCCESS,
            "TRADE_FINISHED": ChannelResult.SUCCESS,
            "WAIT_BUYER_PAY": ChannelResult.PROCESSING,
            "TRADE_CLOSED": ChannelResult.CLOSED,
        }[data["trade_status"]]
        trade_no = data.get("trade_no")
        if trade_no is None and (notify or result != ChannelResult.PROCESSING):
            raise ValueError
        total = cls._fen(data["total_amount"])
        if payment is not None and (
            total != payment.amount_fen or data["out_trade_no"] != payment.out_trade_no
        ):
            raise ServiceException(Codes.FACT_MISMATCH)
        paid = None
        if result == ChannelResult.SUCCESS:
            paid = cls._utc(data["gmt_payment" if notify else "send_pay_date"])
        return PaymentFact(
            binding=binding,
            out_trade_no=data["out_trade_no"],
            trade_no=trade_no,
            amount_fen=total,
            currency="CNY",
            occurred_at=paid,
            result=result,
            verified=evidence | {"AMOUNT"},
            failure=None,
        )

    @classmethod
    def _refund(
        cls, request: RefundRequest, data: dict, original: PaymentFact | None
    ) -> RefundFact:
        payment = request.payment
        evidence = cls._identity(payment.binding, data, notify=False)
        if data["trade_no"] != request.trade_no:
            raise ServiceException(Codes.FACT_MISMATCH)
        if original is None:
            # 状态与资金变化均为官方选填项，缺少任一相应成功依据均待查。
            if data.get("refund_status") != "REFUND_SUCCESS":
                return PayTransport.unknown(request, "PROVIDER_UNAVAILABLE")
            if data["out_request_no"] != request.out_refund_no:
                raise ServiceException(Codes.FACT_MISMATCH)
            total = cls._fen(data["total_amount"])
            refund = cls._fen(data["refund_amount"])
            evidence.add("REFUND")
        else:
            # 同步接口不回传原额、商户退款号。原额取独立签名查单，不能用请求金额补齐。
            if (
                "out_request_no" in data
                and data["out_request_no"] != request.out_refund_no
                or "total_amount" in data
                and cls._fen(data["total_amount"]) != original.amount_fen
            ):
                raise ServiceException(Codes.FACT_MISMATCH)
            if data.get("fund_change") != "Y":
                return PayTransport.unknown(request, "PROVIDER_UNAVAILABLE")
            total = original.amount_fen
            refund = cls._fen(data["refund_fee"])
        if total != payment.amount_fen or refund != request.amount_fen:
            raise ServiceException(Codes.FACT_MISMATCH)
        # 同步退可能缺少执行时间，保留在途并按原请求号查退。
        at = cls._utc(data["gmt_refund_pay"]) if "gmt_refund_pay" in data else None
        return RefundFact(
            binding=payment.binding,
            out_trade_no=data["out_trade_no"],
            trade_no=data["trade_no"],
            out_refund_no=request.out_refund_no,
            original_amount_fen=total,
            channel_refund_no=None,
            amount_fen=refund,
            currency="CNY",
            occurred_at=at,
            result=ChannelResult.SUCCESS if at is not None else ChannelResult.PROCESSING,
            verified=evidence | {"AMOUNT", "ORIGINAL_AMOUNT"},
            failure=None,
        )

    async def parse_notify(self, request: NotifyRequest) -> PaymentFact:
        return await self.transport.crypto(self._notify, self._bound(request.binding), request)

    @classmethod
    def _notify(cls, keys: Keys, request: NotifyRequest) -> PaymentFact:
        if request.kind != "PAYMENT" or re.search(rb"%(?![0-9A-Fa-f]{2})", request.body):
            raise ValueError
        params = PayTransport.unique(
            parse_qsl(
                request.body.decode("utf-8"),
                keep_blank_values=True,
                strict_parsing=True,
                errors="strict",
            )
        )
        if (
            params.pop("sign_type") != "RSA2"
            or params["charset"].lower() != "utf-8"
            or params["notify_type"] != "trade_status_sync"
            or not params["notify_id"].strip()
            or any(not re.fullmatch(r"[a-zA-Z0-9_]+", key) for key in params)
        ):
            raise ValueError
        signature = base64.b64decode(params.pop("sign"), validate=True)
        PayTransport.verify(keys[2], signature, cls._canonical(params))
        return cls._payment(request.binding, params, None)

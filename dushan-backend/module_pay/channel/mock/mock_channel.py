import secrets
from datetime import UTC, datetime
from typing import override

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, hmac
from pydantic import ValidationError

from framework.common.exception import ServiceException
from framework.starter_cache.public import CacheException, CacheHandler
from framework.starter_di.public import Inject, conditional, service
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
from module_pay.channel.mock.mock_cache_key_constants import MockCacheKeyConstants
from module_pay.config.pay_settings import PaySettings
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.enums.action_enum import Action
from module_pay.definitions.enums.channel_result_enum import ChannelResult
from module_pay.definitions.enums.product_enum import Product


@conditional(lambda config: config.get_config(PaySettings).mock_enabled)
@service(providers=[PayChannel])
class MockChannel(PayChannel):
    """隔离渠道的收款与关闭争用同一个外单号，接口重启后仍可独立查回。"""

    product = Product.MOCK
    settings: PaySettings = Inject()
    cache: CacheHandler = Inject()

    def __init__(self) -> None:
        self._key = secrets.token_bytes(32)

    def _check(self, binding: Binding) -> None:
        if (
            not self.settings.mock_enabled
            or self.settings.mode not in ("dev", "test")
            or binding.product != self.product
            or binding.merchant_no != "MOCK"
            or binding.gateway_app_id != "MOCK"
            or not any(
                item.product == self.product and item.credential_ref == binding.credential_ref
                for item in self.settings.credentials
            )
        ):
            raise ServiceException(Errors.ENVIRONMENT_DENIED)

    async def _exchange(
        self, key: str, result: PaymentFact | None, *, expected: str | None = None
    ) -> str | None:
        # 原始文本比较避免在脚本里转换长整型 ID。只有首次受理或匹配的处理中记录可以写入。
        args = () if result is None else (result.model_dump_json(),)
        if expected is not None:
            args += (expected,)
        try:
            return await self.cache.eval_atomic(
                MockCacheKeyConstants.RESULT,
                (key,),
                """
                if #ARGV == 1 then
                    redis.call('SETNX', KEYS[1], ARGV[1])
                elseif #ARGV == 2 and redis.call('GET', KEYS[1]) == ARGV[2] then
                    redis.call('SET', KEYS[1], ARGV[1])
                end
                return redis.call('GET', KEYS[1])
                """,
                args,
            )
        except CacheException:
            raise ServiceException(Errors.PROVIDER_UNAVAILABLE) from None

    @staticmethod
    def _payment(request: PaymentRequest, result: ChannelResult) -> PaymentFact:
        paid = result == ChannelResult.SUCCESS
        accepted = result == ChannelResult.PROCESSING
        verified = set() if result == ChannelResult.UNKNOWN else {"MOCK"}
        if paid or accepted:
            verified.update(("AMOUNT", "CURRENCY"))
        if paid:
            verified.add("TRADE")
        return PaymentFact(
            binding=request.binding,
            out_trade_no=request.out_trade_no,
            trade_no=f"M{request.attempt_id}" if paid else None,
            amount_fen=request.amount_fen if paid or accepted else None,
            currency=request.currency if paid or accepted else None,
            occurred_at=datetime.now(UTC).replace(tzinfo=None, microsecond=0) if paid else None,
            result=result,
            verified=verified,
            failure=None,
        )

    def _bound[F: PaymentFact](self, fact: F, request: PaymentRequest) -> F:
        # 历史事实保持原样。仅同一收款身份可以使用当前受管引用核账。
        binding = request.binding
        if (
            fact.binding.model_copy(update={"credential_ref": binding.credential_ref}) != binding
            or fact.out_trade_no != request.out_trade_no
            or fact.amount_fen is not None
            and fact.amount_fen != request.amount_fen
            or fact.currency is not None
            and fact.currency != request.currency
        ):
            raise ServiceException(Errors.FACT_MISMATCH)
        self._check(fact.binding)
        return fact.model_copy(update={"binding": binding})

    async def _payment_state(
        self, request: PaymentRequest, target: ChannelResult | None
    ) -> PaymentFact:
        self._check(request.binding)
        key = f"P:{request.out_trade_no}"
        accept = self._payment(request, target) if target == ChannelResult.PROCESSING else None
        raw = await self._exchange(key, accept)
        if raw is None:
            return self._payment(request, ChannelResult.UNKNOWN)
        fact = self._bound(PaymentFact.model_validate_json(raw), request)
        if fact.result == ChannelResult.PROCESSING and target in (
            ChannelResult.CLOSED,
            ChannelResult.SUCCESS,
        ):
            raw = await self._exchange(key, self._payment(request, target), expected=raw)
            if raw is None:
                return self._payment(request, ChannelResult.UNKNOWN)
            return self._bound(PaymentFact.model_validate_json(raw), request)
        return fact

    @override
    async def submit(self, request: PaymentRequest) -> SubmitResult:
        fact = await self._payment_state(request, ChannelResult.PROCESSING)
        accepted = fact.result == ChannelResult.PROCESSING
        return SubmitResult(
            fact=fact,
            payment_action=PaymentAction(
                product=self.product,
                attempt_id=request.attempt_id,
                action=Action.MOCK if accepted else Action.NONE,
                payload=f"mockpay:{request.attempt_id}" if accepted else None,
            ),
        )

    @override
    async def query(self, request: PaymentRequest) -> PaymentFact:
        return await self._payment_state(request, None)

    @override
    async def close(self, request: PaymentRequest) -> PaymentFact:
        return await self._payment_state(request, ChannelResult.CLOSED)

    async def mark(self, request: PaymentRequest) -> PaymentFact:
        if datetime.now(UTC).replace(tzinfo=None) >= request.expires_at:
            raise ServiceException(Errors.MOCK_MARK_DENIED)
        fact = await self._payment_state(request, ChannelResult.SUCCESS)
        if fact.result != ChannelResult.SUCCESS:
            raise ServiceException(Errors.MOCK_MARK_DENIED)
        return await self.parse_notify(self._notify(fact))

    @override
    async def refund(self, request: RefundRequest) -> RefundFact:
        payment = await self.query(request.payment)
        if (
            payment.result != ChannelResult.SUCCESS
            or payment.trade_no != request.trade_no
            or payment.binding != request.payment.binding
            or payment.amount_fen != request.amount_fen
        ):
            raise ServiceException(Errors.FACT_MISMATCH)
        fact = RefundFact(
            binding=payment.binding,
            out_trade_no=payment.out_trade_no,
            trade_no=payment.trade_no,
            amount_fen=request.amount_fen,
            currency=payment.currency,
            occurred_at=datetime.now(UTC).replace(tzinfo=None, microsecond=0),
            result=ChannelResult.SUCCESS,
            verified=payment.verified | {"REFUND", "ORIGINAL_AMOUNT"},
            failure=None,
            out_refund_no=request.out_refund_no,
            original_amount_fen=payment.amount_fen,
            channel_refund_no=None,
        )
        raw = await self._exchange(f"R:{request.out_refund_no}", fact)
        return await self.parse_notify(self._notify(self._refund_fact(raw, request)))

    def _refund_fact(self, raw: str, request: RefundRequest) -> RefundFact:
        fact = self._bound(RefundFact.model_validate_json(raw), request.payment)
        if (
            fact.out_refund_no != request.out_refund_no
            or fact.trade_no != request.trade_no
            or fact.original_amount_fen != request.payment.amount_fen
        ):
            raise ServiceException(Errors.FACT_MISMATCH)
        return fact

    @override
    async def query_refund(self, request: RefundRequest) -> RefundFact:
        self._check(request.payment.binding)
        raw = await self._exchange(f"R:{request.out_refund_no}", None)
        if raw is None:
            return RefundFact(
                binding=request.payment.binding,
                out_trade_no=request.payment.out_trade_no,
                trade_no=None,
                amount_fen=None,
                currency=None,
                occurred_at=None,
                result=ChannelResult.UNKNOWN,
                verified=set(),
                failure=None,
                out_refund_no=request.out_refund_no,
                original_amount_fen=None,
                channel_refund_no=None,
            )
        return self._refund_fact(raw, request)

    def _notify(self, fact: PaymentFact) -> NotifyRequest:
        body = fact.model_dump_json().encode()
        signer = hmac.HMAC(self._key, hashes.SHA256())
        signer.update(body)
        return NotifyRequest(
            binding=fact.binding,
            kind="REFUND" if isinstance(fact, RefundFact) else "PAYMENT",
            body=body,
            headers=((b"mock-signature", signer.finalize()),),
        )

    @override
    async def parse_notify(self, request: NotifyRequest) -> PaymentFact | RefundFact:
        self._check(request.binding)
        if (
            len(request.body) > self.settings.max_body_bytes
            or len(request.headers) != 1
            or request.headers[0][0] != b"mock-signature"
        ):
            raise ServiceException(Errors.PROTOCOL_INVALID)
        verifier = hmac.HMAC(self._key, hashes.SHA256())
        verifier.update(request.body)
        model = RefundFact if request.kind == "REFUND" else PaymentFact
        try:
            verifier.verify(request.headers[0][1])
            fact = model.model_validate_json(request.body)
        except (InvalidSignature, ValidationError):
            raise ServiceException(Errors.PROTOCOL_INVALID) from None
        if fact.binding != request.binding or fact.result != ChannelResult.SUCCESS:
            raise ServiceException(Errors.FACT_MISMATCH)
        return fact

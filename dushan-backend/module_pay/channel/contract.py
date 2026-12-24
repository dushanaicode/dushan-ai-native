from typing import Literal, Protocol, Self, runtime_checkable
from urllib.parse import parse_qsl, urlsplit

from pydantic import ConfigDict, Field, StrictBytes, model_validator

from framework.common.schemas import BaseDTO
from module_pay.config.credential_settings import CredentialRef, Identity
from module_pay.definitions.constants.pay_types import (
    AmountFen,
    Currency,
    Identifier,
    Number,
    ShortNumber,
    Subject,
    TradeNumber,
    UtcTime,
)
from module_pay.definitions.enums.action_enum import Action
from module_pay.definitions.enums.channel_result_enum import ChannelResult
from module_pay.definitions.enums.product_enum import Product
from module_pay.definitions.enums.provider_enum import Provider

Evidence = Literal[
    "SIGNATURE",
    "DECRYPTION",
    "MERCHANT",
    "APP",
    "TRADE",
    "AMOUNT",
    "CURRENCY",
    "REFUND",
    "ORIGINAL_AMOUNT",
    "MOCK",
]
Failure = Literal["PROTOCOL_INVALID", "PROVIDER_UNAVAILABLE", "PROVIDER_REJECTED", "FACT_MISMATCH"]
Acceptance = Literal["COMMITTED", "DUPLICATE", "REJECTED", "UNKNOWN"]


class Binding(BaseDTO, frozen=True):
    channel_id: Identifier
    app_id: Identifier
    product: Product
    merchant_no: Identity
    gateway_app_id: Identity
    credential_ref: CredentialRef

    @property
    def provider(self) -> Provider:
        return {
            Product.WX_NATIVE: Provider.WECHAT,
            Product.ALI_PC: Provider.ALIPAY,
            Product.MOCK: Provider.MOCK,
        }[self.product]


class PaymentRequest(BaseDTO, frozen=True):
    binding: Binding
    attempt_id: Identifier
    out_trade_no: TradeNumber
    subject: Subject
    amount_fen: AmountFen
    currency: Currency
    expires_at: UtcTime


class RefundRequest(BaseDTO, frozen=True):
    payment: PaymentRequest
    trade_no: Number
    out_refund_no: ShortNumber
    amount_fen: AmountFen

    @model_validator(mode="after")
    def require_full_amount(self) -> Self:
        if self.amount_fen != self.payment.amount_fen:
            raise ValueError("pay.error.invalid_amount")
        return self


class NotifyRequest(BaseDTO, frozen=True):
    """保留原始头部顺序和重复字段，内容不参与展示或诊断。"""

    model_config = ConfigDict(hide_input_in_errors=True)
    binding: Binding
    kind: Literal["PAYMENT", "REFUND"]
    headers: tuple[tuple[StrictBytes, StrictBytes], ...] = Field(repr=False, exclude=True)
    body: StrictBytes = Field(repr=False, exclude=True)


class PaymentFact(BaseDTO, frozen=True):
    """未获证据的字段显式为空，禁止取请求值补成已核实。REJECTED 仅代表明确未生效。"""

    binding: Binding
    out_trade_no: TradeNumber
    trade_no: Number | None
    amount_fen: AmountFen | None
    currency: Currency | None
    occurred_at: UtcTime | None
    result: ChannelResult
    verified: frozenset[Evidence]
    failure: Failure | None

    @model_validator(mode="after")
    def check_result(self) -> Self:
        authority = "MOCK" if self.binding.product == Product.MOCK else "SIGNATURE"
        if (
            self.result in (ChannelResult.SUCCESS, ChannelResult.REJECTED, ChannelResult.CLOSED)
            and authority not in self.verified
        ):
            raise ValueError("pay.error.protocol_invalid")
        if self.result == ChannelResult.SUCCESS and (
            self.trade_no is None
            or self.amount_fen is None
            or self.currency is None
            or self.occurred_at is None
            or self.failure is not None
        ):
            raise ValueError("pay.error.protocol_invalid")
        if (self.result == ChannelResult.REJECTED) != (self.failure == "PROVIDER_REJECTED"):
            raise ValueError("pay.error.provider_rejected")
        return self


class RefundFact(PaymentFact):
    out_refund_no: ShortNumber
    original_amount_fen: AmountFen | None
    channel_refund_no: Number | None

    @model_validator(mode="after")
    def check_refund(self) -> Self:
        if self.result == ChannelResult.SUCCESS and self.original_amount_fen is None:
            raise ValueError("pay.error.protocol_invalid")
        return self


class PaymentAction(BaseDTO, frozen=True):
    model_config = ConfigDict(hide_input_in_errors=True)
    product: Product
    attempt_id: Identifier
    action: Action
    payload: str | None = Field(repr=False, exclude=True)

    @model_validator(mode="after")
    def check_payload(self) -> Self:
        if self.action == Action.NONE:
            valid = self.payload is None
        elif self.payload is None:
            valid = False
        elif self.action == Action.MOCK:
            valid = self.product == Product.MOCK and self.payload == f"mockpay:{self.attempt_id}"
        elif self.action == Action.QR:
            valid = self.product == Product.WX_NATIVE and bool(self.payload.strip())
        else:
            valid = self.product == Product.ALI_PC and self._is_gateway_url(self.payload)
        if not valid:
            raise ValueError("pay.action.invalid")
        return self

    @staticmethod
    def _is_gateway_url(value: str) -> bool:
        if (
            not value.startswith("https://openapi.alipay.com/gateway.do?")
            or "#" in value
            or not value.isascii()
            or not value.isprintable()
            or " " in value
        ):
            return False
        try:
            pairs = parse_qsl(
                urlsplit(value).query, keep_blank_values=True, strict_parsing=True, errors="strict"
            )
        except ValueError:
            # 查询串错误可能包含原始字段，外层只报告动作分类。
            return False
        params = dict(pairs)
        return (
            len(params) == len(pairs)
            and {"sign", "sign_type", "method"}.issubset(params)
            and bool(params["sign"].strip())
            and params["sign_type"] == "RSA2"
            and params["method"] == "alipay.trade.page.pay"
            and not {"return_url", "quit_url"}.intersection(params)
        )


class SubmitResult(BaseDTO, frozen=True):
    model_config = ConfigDict(hide_input_in_errors=True)
    fact: PaymentFact
    payment_action: PaymentAction

    @model_validator(mode="after")
    def check_action(self) -> Self:
        action = self.payment_action
        if action.product != self.fact.binding.product or (
            action.action != Action.NONE
            and (self.fact.result != ChannelResult.PROCESSING or self.fact.failure is not None)
        ):
            raise ValueError("pay.action.invalid")
        return self


@runtime_checkable
class PayChannel(Protocol):
    """协议错误在无可信事实时抛受控业务异常。已发出且结果未明时返回 UNKNOWN。"""

    product: Product

    async def submit(self, request: PaymentRequest) -> SubmitResult: ...
    async def query(self, request: PaymentRequest) -> PaymentFact: ...
    async def close(self, request: PaymentRequest) -> PaymentFact: ...
    async def refund(self, request: RefundRequest) -> RefundFact: ...
    async def query_refund(self, request: RefundRequest) -> RefundFact: ...
    async def parse_notify(self, request: NotifyRequest) -> PaymentFact | RefundFact: ...


@runtime_checkable
class PayFactReceiver(Protocol):
    """确认服务持有主库短事务。仅 COMMITTED 和核实的 DUPLICATE 可回复成功。"""

    async def accept_payment(self, fact: PaymentFact) -> Acceptance: ...
    async def accept_refund(self, fact: RefundFact) -> Acceptance: ...

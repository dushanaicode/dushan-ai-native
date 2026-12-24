from typing import Annotated, Literal, get_args

from pydantic import Field, NaiveDatetime, StringConstraints

AmountFen = Annotated[int, Field(strict=True, ge=1, le=9_999_999_999)]
Version = Annotated[int, Field(strict=True, ge=1)]
Count = Annotated[int, Field(strict=True, ge=0)]
Identifier = Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]
RequestKey = Annotated[str, Field(pattern=r"^[0-9A-F]{32}$")]
Number = Annotated[str, Field(pattern=r"^[A-Z0-9]{1,64}$")]
TradeNumber = Annotated[str, Field(pattern=r"^[A-Z0-9]{6,32}$")]
ShortNumber = Annotated[str, Field(pattern=r"^[A-Z0-9]{1,32}$")]
Code = Literal[
    "NOT_FOUND",
    "VERSION_CONFLICT",
    "KEY_CONFLICT",
    "RESULT_UNKNOWN",
    "APP_DISABLED",
    "CHANNEL_UNAVAILABLE",
    "BINDING_INVALID",
    "ENVIRONMENT_DENIED",
    "PRODUCT_ALREADY_BOUND",
    "INVALID_AMOUNT",
    "ORDER_EXPIRED",
    "NOT_PAYABLE",
    "ATTEMPT_ACTIVE",
    "NOT_CANCELLABLE",
    "REVIEW_REQUIRED",
    "NOT_REFUNDABLE",
    "REFUND_EXISTS",
    "RETRY_DENIED",
    "NOTICE_RETRY_DENIED",
    "PROTOCOL_INVALID",
    "PROVIDER_UNAVAILABLE",
    "PROVIDER_REJECTED",
    "FACT_MISMATCH",
    "MEMBER_UNAVAILABLE",
    "DEMO_CONFLICT",
    "MOCK_MARK_DENIED",
]
Subject = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=127)]
Currency = Literal["CNY"]
AppCode = Literal["DEMO", "TRADE"]
APP_CODES = frozenset(get_args(AppCode))
UtcTime = NaiveDatetime

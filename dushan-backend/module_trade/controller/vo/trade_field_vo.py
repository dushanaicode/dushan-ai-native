from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, Field

from framework.common.contracts import SnowflakeId
from framework.common.schemas import BaseVO


def valid_time(value: str) -> str:
    datetime.fromisoformat(value)
    return value


# 只接受合同约定的线上值，ID 不接受数字，时间不接受偏移或小数秒。
Id = Annotated[
    str,
    Field(pattern=r"^[1-9][0-9]{0,18}$"),
    AfterValidator(SnowflakeId.format),
]
Utc = Annotated[
    str,
    Field(
        pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}$",
        json_schema_extra={"format": "date-time"},
    ),
    AfterValidator(valid_time),
]
Text32 = Annotated[str, Field(pattern=r"\S", max_length=32)]
Text64 = Annotated[str, Field(pattern=r"\S", max_length=64)]
Text128 = Annotated[str, Field(pattern=r"\S", max_length=128)]
Text256 = Annotated[str, Field(pattern=r"\S", max_length=256)]
Text512 = Annotated[str, Field(pattern=r"\S", max_length=512)]
Quantity = Annotated[int, Field(strict=True, ge=1, le=99)]
Fulfillment = Literal["MANUAL", "EXPRESS"]
OrderState = Literal[
    "WAIT_PAY",
    "TO_FULFILL",
    "FULFILLING",
    "SHIPPED",
    "COMPLETED",
    "CANCELLED",
    "REFUNDED",
]
RefundState = Literal["REQUESTED", "APPROVED", "REJECTED", "SUCCESS"]
Actor = Literal["ADMIN", "MEMBER", "JOB", "PAY_NOTICE"]
Action = Literal[
    "CREATE",
    "CANCEL",
    "PAID",
    "CLAIM",
    "RELEASE",
    "SHIP",
    "COMPLETE",
    "RECEIVE",
    "AUTO_RECEIVE",
    "APPLY",
    "REJECT",
    "APPROVE",
    "REFUNDED",
]


class WireVO(BaseVO, validate_by_name=False):
    """只接受公开别名，沿用项目的额外字段拒绝和序列化约定。"""


class ReceiverVO(WireVO):
    name: Text32
    mobile: Text32
    full_address: Text512

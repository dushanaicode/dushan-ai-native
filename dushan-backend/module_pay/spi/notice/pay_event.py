from typing import Annotated, Self

from pydantic import BeforeValidator, ConfigDict, PlainSerializer, WithJsonSchema, model_validator
from pydantic.alias_generators import to_camel

from framework.common.contracts import SnowflakeId
from framework.common.schemas import BaseDTO
from module_pay.definitions.constants.pay_types import (
    AmountFen,
    AppCode,
    Currency,
    RequestKey,
    ShortNumber,
    UtcTime,
)
from module_pay.definitions.enums.event_type_enum import EventType

EventId = Annotated[
    int,
    BeforeValidator(SnowflakeId.format),
    PlainSerializer(str, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": "^[1-9][0-9]{0,18}$"}),
]


class PayEvent(BaseDTO):
    model_config = ConfigDict(
        frozen=True,
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )
    event_no: ShortNumber
    type: EventType
    app_code: AppCode
    biz_no: RequestKey
    order_id: EventId
    member_id: EventId
    amount_fen: AmountFen
    currency: Currency
    occurred_at: UtcTime
    refund_id: EventId | None
    biz_refund_no: RequestKey | None

    @model_validator(mode="after")
    def validate_refund(self) -> Self:
        refund = self.type == EventType.REFUNDED
        if (self.refund_id is not None) != refund or (self.biz_refund_no is not None) != refund:
            raise ValueError("pay.event.refund")
        return self

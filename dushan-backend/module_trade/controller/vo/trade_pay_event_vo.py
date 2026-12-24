from typing import Annotated, Literal

from pydantic import BeforeValidator, TypeAdapter

from module_pay.definitions.constants.pay_types import UtcTime
from module_pay.spi.notice.pay_event import EventId, PayEvent
from module_trade.controller.vo.trade_field_vo import Id, Utc

WireEventId = Annotated[
    EventId,
    BeforeValidator(TypeAdapter(Id).validate_python, json_schema_input_type=Id),
]


class TradePayEvent(PayEvent, validate_by_name=False):
    app_code: Literal["TRADE"]
    order_id: WireEventId
    member_id: WireEventId
    refund_id: WireEventId | None
    occurred_at: Annotated[
        UtcTime,
        BeforeValidator(TypeAdapter(Utc).validate_python, json_schema_input_type=Utc),
    ]

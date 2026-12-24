from pydantic import StrictBool

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_pay.definitions.constants.pay_types import (
    AmountFen,
    Count,
    Currency,
    RequestKey,
    Subject,
    UtcTime,
    Version,
)
from module_pay.definitions.enums.order_state_enum import OrderState


class PayOrderSummaryRespVO(BaseVO):
    id: SnowflakeIdStr
    app_id: SnowflakeIdStr
    app_name: str
    biz_no: RequestKey
    member_id: SnowflakeIdStr
    member_nickname: str | None
    subject: Subject
    amount_fen: AmountFen
    currency: Currency
    state: OrderState
    expires_at: UtcTime
    attempt_count: Count
    paid_seq: Version | None
    paid_at: UtcTime | None
    closed_at: UtcTime | None
    review_required: StrictBool
    version: Version
    create_time: UtcTime

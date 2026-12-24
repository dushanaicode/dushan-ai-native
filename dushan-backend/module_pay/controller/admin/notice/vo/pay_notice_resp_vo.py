from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_pay.definitions.constants.pay_types import (
    Code,
    Count,
    RequestKey,
    ShortNumber,
    UtcTime,
    Version,
)
from module_pay.definitions.enums.event_type_enum import EventType
from module_pay.definitions.enums.notice_state_enum import NoticeState


class PayNoticeRespVO(BaseVO):
    id: SnowflakeIdStr
    event_no: ShortNumber
    order_id: SnowflakeIdStr
    biz_no: RequestKey
    refund_id: SnowflakeIdStr | None
    event_type: EventType
    state: NoticeState
    attempts: Count
    next_at: UtcTime | None
    last_code: Code | None
    done_at: UtcTime | None
    version: Version
    create_time: UtcTime

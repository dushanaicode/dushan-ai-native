from framework.common.contracts import DateTimeRangeInput
from module_pay.controller.app.order.vo.pay_page_req_vo import PayPageReqVO
from module_pay.definitions.constants.pay_types import RequestKey, ShortNumber
from module_pay.definitions.enums.event_type_enum import EventType
from module_pay.definitions.enums.notice_state_enum import NoticeState


class PayNoticePageReqVO(PayPageReqVO, validate_by_name=False):
    event_no: ShortNumber | None = None
    biz_no: RequestKey | None = None
    event_type: EventType | None = None
    state: NoticeState | None = None
    create_time: DateTimeRangeInput | None = None

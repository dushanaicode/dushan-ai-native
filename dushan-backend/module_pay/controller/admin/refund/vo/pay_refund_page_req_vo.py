from framework.common.contracts import DateTimeRangeInput, SnowflakeIdInput
from module_pay.controller.app.order.vo.pay_page_req_vo import PayPageReqVO
from module_pay.definitions.constants.pay_types import RequestKey, ShortNumber
from module_pay.definitions.enums.refund_state_enum import RefundState


class PayRefundPageReqVO(PayPageReqVO, validate_by_name=False):
    order_id: SnowflakeIdInput | None = None
    biz_refund_no: RequestKey | None = None
    out_refund_no: ShortNumber | None = None
    state: RefundState | None = None
    create_time: DateTimeRangeInput | None = None

from framework.common.contracts import DateTimeRangeInput, SnowflakeIdInput
from module_pay.controller.app.order.vo.pay_page_req_vo import PayPageReqVO
from module_pay.definitions.constants.pay_types import RequestKey, TradeNumber
from module_pay.definitions.enums.order_state_enum import OrderState


class PayOrderPageReqVO(PayPageReqVO, validate_by_name=False):
    app_id: SnowflakeIdInput | None = None
    biz_no: RequestKey | None = None
    out_trade_no: TradeNumber | None = None
    state: OrderState | None = None
    review_required: bool | None = None
    create_time: DateTimeRangeInput | None = None

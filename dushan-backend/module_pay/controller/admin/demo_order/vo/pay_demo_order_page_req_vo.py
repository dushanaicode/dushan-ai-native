from framework.common.contracts import DateTimeRangeInput, SnowflakeIdInput
from module_pay.controller.app.order.vo.pay_page_req_vo import PayPageReqVO


class PayDemoOrderPageReqVO(PayPageReqVO, validate_by_name=False):
    member_id: SnowflakeIdInput | None = None
    pay_order_id: SnowflakeIdInput | None = None
    paid: bool | None = None
    refunded: bool | None = None
    create_time: DateTimeRangeInput | None = None

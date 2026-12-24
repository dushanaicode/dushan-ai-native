from pydantic import Field

from module_pay.controller.app.order.vo.pay_page_req_vo import PayPageReqVO


class PayAppPageReqVO(PayPageReqVO, validate_by_name=False):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    status: int | None = Field(default=None, ge=0, le=1, description="状态，参见 StatusEnum")

from pydantic import Field

from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO


class PayAppUpdateReqVO(PayVersionReqVO, validate_by_name=False):
    name: str = Field(min_length=1, max_length=64, pattern=r"\S")

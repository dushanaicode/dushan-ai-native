from pydantic import Field, StrictInt

from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO


class PayStatusReqVO(PayVersionReqVO, validate_by_name=False):
    status: StrictInt = Field(ge=0, le=1, description="状态，参见 StatusEnum 枚举类")

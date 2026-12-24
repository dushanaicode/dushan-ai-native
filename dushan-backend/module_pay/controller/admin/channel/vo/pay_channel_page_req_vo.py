from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from module_pay.controller.app.order.vo.pay_page_req_vo import PayPageReqVO
from module_pay.definitions.enums.product_enum import Product


class PayChannelPageReqVO(PayPageReqVO, validate_by_name=False):
    app_id: SnowflakeIdInput | None = None
    product: Product | None = None
    status: int | None = Field(default=None, ge=0, le=1, description="状态，参见 StatusEnum")

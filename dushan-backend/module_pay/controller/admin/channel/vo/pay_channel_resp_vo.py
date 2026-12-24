from pydantic import Field, StrictBool, StrictInt

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_pay.definitions.constants.pay_types import Version
from module_pay.definitions.enums.product_enum import Product


class PayChannelRespVO(BaseVO):
    id: SnowflakeIdStr
    app_id: SnowflakeIdStr
    app_name: str
    product: Product
    merchant_mask: str
    gateway_app_mask: str
    binding_valid: StrictBool
    status: StrictInt = Field(ge=0, le=1, description="状态，参见 StatusEnum")
    version: Version

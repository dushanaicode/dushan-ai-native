from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from module_pay.definitions.constants.pay_types import RequestKey, Version
from module_pay.definitions.enums.product_enum import Product


class PaySubmitReqVO(BaseRequestVO, validate_by_name=False):
    order_id: SnowflakeIdInput
    product: Product
    request_key: RequestKey
    version: Version

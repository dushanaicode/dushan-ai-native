from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from module_product.controller.product_fields import Name


class PropertyValueReqVO(BaseRequestVO):
    id: SnowflakeIdInput | None
    name: Name

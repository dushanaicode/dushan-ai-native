from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseRequestVO
from module_product.controller.admin.vo.property_value_req_vo import PropertyValueReqVO
from module_product.controller.product_fields import Name


class PropertyCreateReqVO(BaseRequestVO):
    name: Name
    values: Annotated[list[PropertyValueReqVO], Field(min_length=1, max_length=100)]

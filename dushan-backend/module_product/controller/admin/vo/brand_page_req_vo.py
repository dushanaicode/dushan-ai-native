from typing import Annotated

from pydantic import Field

from framework.common.page import PageQuery
from module_product.controller.product_fields import Name


class BrandPageReqVO(PageQuery):
    name: Name | None = None
    status: Annotated[int, Field(ge=0, le=1)] | None = Field(
        default=None, description="状态，参见 StatusEnum"
    )

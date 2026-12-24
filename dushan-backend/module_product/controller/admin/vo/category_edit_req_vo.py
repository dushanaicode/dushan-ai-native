from pydantic import Field

from framework.common.schemas import BaseRequestVO
from module_product.controller.product_fields import ImageUrl, Name, Quantity, Switch


class CategoryEditReqVO(BaseRequestVO):
    name: Name
    image_url: ImageUrl | None
    sort: Quantity
    status: Switch = Field(description="状态，参见 StatusEnum 枚举类")

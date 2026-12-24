from typing import Annotated

from pydantic import Field, StringConstraints, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from module_product.controller.admin.vo.sku_req_vo import SkuReqVO
from module_product.controller.product_fields import ImageUrl, ProductName, Quantity
from module_product.definitions.constants.stock_types import FulfillmentType


class SpuCreateReqVO(BaseRequestVO):
    fulfillment_type: FulfillmentType
    name: ProductName
    category_id: SnowflakeIdInput
    brand_id: SnowflakeIdInput | None
    description: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
        | None
    )
    sort: Quantity
    image_urls: Annotated[list[ImageUrl], Field(max_length=9)]
    skus: Annotated[list[SkuReqVO], Field(max_length=100)]

    @field_validator("image_urls")
    @classmethod
    def distinct_images(cls, urls: list[str]) -> list[str]:
        if len(set(urls)) != len(urls):
            raise PydanticCustomError("validation.product.duplicate_image", "商品图不能重复")
        return urls

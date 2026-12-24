from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from module_product.controller.admin.vo.spec_req_vo import SpecReqVO
from module_product.controller.product_fields import ImageUrl, Price, Quantity
from module_product.definitions.constants.stock_types import AmountFen


class SkuReqVO(BaseRequestVO):
    id: SnowflakeIdInput | None
    specs: Annotated[list[SpecReqVO], Field(max_length=3)]
    price_fen: AmountFen
    market_price_fen: Price | None
    cost_price_fen: Price | None
    stock: Quantity
    barcode: Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9._-]{0,63}$")] | None
    image_url: ImageUrl | None

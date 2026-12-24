from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_product.controller.admin.vo.spec_resp_vo import SpecRespVO


class PublicSkuRespVO(BaseVO):
    id: SnowflakeIdStr
    specs: list[SpecRespVO]
    price_fen: int
    market_price_fen: int | None
    image_url: str | None
    in_stock: bool

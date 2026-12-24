from module_product.controller.app.vo.public_sku_resp_vo import PublicSkuRespVO
from module_product.controller.app.vo.public_spu_resp_vo import PublicSpuRespVO
from module_product.definitions.constants.stock_types import FulfillmentType, Version


class PublicSpuDetailRespVO(PublicSpuRespVO):
    spu_version: Version
    fulfillment_type: FulfillmentType
    description: str | None
    image_urls: list[str]
    skus: list[PublicSkuRespVO]

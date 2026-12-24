from module_product.controller.admin.vo.sku_resp_vo import SkuRespVO
from module_product.controller.admin.vo.spu_resp_vo import SpuRespVO
from module_product.definitions.constants.stock_types import FulfillmentType


class SpuDetailRespVO(SpuRespVO):
    fulfillment_type: FulfillmentType
    description: str | None
    image_urls: list[str]
    skus: list[SkuRespVO]

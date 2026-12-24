from framework.common.contracts import SnowflakeIdInput
from framework.common.page import PageQuery
from module_product.controller.product_fields import ProductName


class PublicSpuPageReqVO(PageQuery):
    keyword: ProductName | None = None
    category_id: SnowflakeIdInput | None = None
    brand_id: SnowflakeIdInput | None = None

from framework.common.page import PageQuery
from module_product.controller.product_fields import Name


class PropertyPageReqVO(PageQuery):
    name: Name | None = None

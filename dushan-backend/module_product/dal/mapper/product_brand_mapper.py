from __future__ import annotations

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_di.public import mapper
from module_product.controller.admin.vo.brand_page_req_vo import BrandPageReqVO
from module_product.dal.dataobject.product_brand_do import ProductBrandDO
from module_product.dal.mapper.product_mapper import ProductMapper


@mapper()
class ProductBrandMapper(ProductMapper[ProductBrandDO]):
    def __init__(self) -> None:
        super().__init__(ProductBrandDO)

    async def page(self, req: BrandPageReqVO) -> PageResult[ProductBrandDO]:
        brand = ProductBrandDO
        statement = select(brand).order_by(brand.sort, brand.id)
        if req.name is not None:
            statement = statement.where(brand.name.icontains(req.name, autoescape=True, escape="!"))
        if req.status is not None:
            statement = statement.where(brand.status == req.status)
        return await self.paginate_query(statement, req)

from __future__ import annotations

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_di.public import mapper
from module_product.controller.admin.vo.property_page_req_vo import PropertyPageReqVO
from module_product.dal.dataobject.product_property_do import ProductPropertyDO
from module_product.dal.mapper.product_mapper import ProductMapper


@mapper()
class ProductPropertyMapper(ProductMapper[ProductPropertyDO]):
    def __init__(self) -> None:
        super().__init__(ProductPropertyDO)

    async def page(self, req: PropertyPageReqVO) -> PageResult[ProductPropertyDO]:
        prop = ProductPropertyDO
        statement = select(prop).order_by(prop.id)
        if req.name is not None:
            statement = statement.where(prop.name.icontains(req.name, autoescape=True, escape="!"))
        return await self.paginate_query(statement, req)

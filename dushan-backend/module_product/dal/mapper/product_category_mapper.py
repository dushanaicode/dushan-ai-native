from sqlalchemy import select

from framework.common.enums import StatusEnum
from framework.starter_di.public import mapper
from module_product.dal.dataobject.product_category_do import ProductCategoryDO
from module_product.dal.mapper.product_mapper import ProductMapper


@mapper()
class ProductCategoryMapper(ProductMapper[ProductCategoryDO]):
    def __init__(self) -> None:
        super().__init__(ProductCategoryDO)

    async def ordered(self, *, enabled_only: bool) -> list[ProductCategoryDO]:
        category = ProductCategoryDO
        statement = select(category).order_by(category.parent_id, category.sort, category.id)
        if enabled_only:
            statement = statement.where(category.status == StatusEnum.ENABLE.code)
        return list((await self.read_from_primary(statement)).scalars())

    async def parent_id(self, identifier: int) -> int | None:
        statement = select(ProductCategoryDO.parent_id).where(ProductCategoryDO.id == identifier)
        return (await self.read_from_primary(statement)).scalar_one_or_none()

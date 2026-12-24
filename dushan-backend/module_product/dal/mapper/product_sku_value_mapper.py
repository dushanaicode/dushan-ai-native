from sqlalchemy import select

from framework.starter_di.public import mapper
from module_product.dal.dataobject.product_sku_value_do import ProductSkuValueDO
from module_product.dal.mapper.product_mapper import ProductMapper


@mapper()
class ProductSkuValueMapper(ProductMapper[ProductSkuValueDO]):
    def __init__(self) -> None:
        super().__init__(ProductSkuValueDO)

    async def used_values(self, ids: set[int]) -> set[int]:
        link = ProductSkuValueDO
        statement = (
            select(link.value_id)
            .where(link.value_id.in_(ids))
            .order_by(link.value_id, link.sku_id)
            .with_for_update()
        )
        return set((await self.execute(statement)).scalars())

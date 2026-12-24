from sqlalchemy import select

from framework.starter_di.public import mapper
from module_product.dal.dataobject.product_sku_do import ProductSkuDO
from module_product.dal.mapper.product_mapper import ProductMapper


@mapper()
class ProductSkuMapper(ProductMapper[ProductSkuDO]):
    def __init__(self) -> None:
        super().__init__(ProductSkuDO)

    async def occupied(self, barcodes: set[str], spu_id: int | None) -> bool:
        sku = ProductSkuDO
        statement = select(sku.id).where(sku.barcode.in_(barcodes))
        if spu_id is not None:
            statement = statement.where(sku.spu_id != spu_id)
        return (await self.read_from_primary(statement.limit(1))).scalar_one_or_none() is not None

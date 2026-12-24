from framework.starter_di.public import mapper
from module_product.dal.dataobject.product_spu_do import ProductSpuDO
from module_product.dal.mapper.product_mapper import ProductMapper


@mapper()
class ProductSpuMapper(ProductMapper[ProductSpuDO]):
    def __init__(self) -> None:
        super().__init__(ProductSpuDO)

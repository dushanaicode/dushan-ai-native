from framework.starter_di.public import mapper
from module_product.dal.dataobject.product_spu_image_do import ProductSpuImageDO
from module_product.dal.mapper.product_mapper import ProductMapper


@mapper()
class ProductSpuImageMapper(ProductMapper[ProductSpuImageDO]):
    def __init__(self) -> None:
        super().__init__(ProductSpuImageDO)

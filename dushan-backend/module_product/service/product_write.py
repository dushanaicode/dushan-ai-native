from collections.abc import Iterator
from contextlib import contextmanager

from framework.common.exception import ErrorCode, ServiceException
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException
from module_product.dal.dataobject.product_brand_do import ProductBrandDO
from module_product.dal.dataobject.product_category_do import ProductCategoryDO
from module_product.dal.dataobject.product_property_do import ProductPropertyDO
from module_product.dal.dataobject.product_spu_do import ProductSpuDO
from module_product.definitions.constants.error_code_constants import ErrorCodeConstants as Errors


class ProductWrite:
    @staticmethod
    def check_version[T: (ProductCategoryDO, ProductBrandDO, ProductPropertyDO, ProductSpuDO)](
        item: T | None, version: int
    ) -> T:
        if item is None:
            raise ServiceException(Errors.NOT_FOUND)
        if item.version != version:
            raise ServiceException(Errors.VERSION_CONFLICT)
        return item

    @staticmethod
    @contextmanager
    def unique(error: ErrorCode) -> Iterator[None]:
        # 框架已截断驱动详情。只包围业务唯一键已确定的写入，其他失败原样传播。
        try:
            yield
        except DatabaseException as exc:
            if exc.error_code != DatabaseErrorCodes.UNIQUE_VIOLATION:
                raise
            raise ServiceException(error) from None

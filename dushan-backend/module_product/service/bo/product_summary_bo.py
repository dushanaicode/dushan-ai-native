from dataclasses import dataclass

from module_product.dal.dataobject.product_spu_do import ProductSpuDO


@dataclass(frozen=True)
class ProductSummaryBO:
    item: ProductSpuDO
    category_name: str
    brand_name: str | None
    cover_url: str | None
    min_price_fen: int
    max_price_fen: int
    sku_count: int
    total_stock: int
    reserved_stock: int

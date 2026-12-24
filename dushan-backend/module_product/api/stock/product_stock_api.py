from typing import Protocol, runtime_checkable

from module_product.api.stock.dto.product_stock_resp_dto import ProductStockRespDTO
from module_product.definitions.constants.stock_types import (
    AmountFen,
    FulfillmentType,
    Identifier,
    Quantity,
    Version,
)


@runtime_checkable
class ProductStockApi(Protocol):
    """加入交易方的写事务。调用方核对原单、领取归属和首次有效转换，失败整笔回滚。"""

    async def reserve(
        self,
        spu_id: Identifier,
        sku_id: Identifier,
        spu_version: Version,
        expected_unit_price_fen: AmountFen,
        quantity: Quantity,
        fulfillment_type: FulfillmentType,
    ) -> ProductStockRespDTO: ...

    async def release(self, spu_id: Identifier, sku_id: Identifier, quantity: Quantity) -> None: ...

    async def consume(self, spu_id: Identifier, sku_id: Identifier, quantity: Quantity) -> None: ...

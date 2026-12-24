from typing import override

from pydantic import validate_call

from framework.starter_di.public import Inject, service
from module_product.api.stock.dto.product_stock_resp_dto import ProductStockRespDTO
from module_product.api.stock.product_stock_api import ProductStockApi
from module_product.definitions.constants.stock_types import (
    AmountFen,
    FulfillmentType,
    Identifier,
    Quantity,
    Version,
)
from module_product.service.product_spu_service import ProductSpuService


@service(interface=ProductStockApi)
class ProductStockApiImpl(ProductStockApi):
    products: ProductSpuService = Inject()

    @override
    @validate_call
    async def reserve(
        self,
        spu_id: Identifier,
        sku_id: Identifier,
        spu_version: Version,
        expected_unit_price_fen: AmountFen,
        quantity: Quantity,
        fulfillment_type: FulfillmentType,
    ) -> ProductStockRespDTO:
        return await self.products.reserve(
            spu_id, sku_id, spu_version, expected_unit_price_fen, quantity, fulfillment_type
        )

    @override
    @validate_call
    async def release(self, spu_id: Identifier, sku_id: Identifier, quantity: Quantity) -> None:
        await self.products.release(spu_id, sku_id, quantity)

    @override
    @validate_call
    async def consume(self, spu_id: Identifier, sku_id: Identifier, quantity: Quantity) -> None:
        await self.products.consume(spu_id, sku_id, quantity)

from typing import Protocol, runtime_checkable

from module_product.api.stock.dto.product_stock_resp_dto import ProductStockRespDTO
from module_product.controller.admin.vo.delete_req_vo import DeleteReqVO
from module_product.controller.admin.vo.spu_create_req_vo import SpuCreateReqVO
from module_product.controller.admin.vo.spu_status_req_vo import SpuStatusReqVO
from module_product.controller.admin.vo.spu_update_req_vo import SpuUpdateReqVO
from module_product.definitions.constants.stock_types import (
    AmountFen,
    FulfillmentType,
    Identifier,
    Quantity,
    Version,
)


@runtime_checkable
class ProductSpuService(Protocol):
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

    async def create_spu(self, req: SpuCreateReqVO) -> int: ...

    async def update_spu(self, req: SpuUpdateReqVO) -> None: ...

    async def delete_spu(self, req: DeleteReqVO) -> None: ...

    async def update_status_spu(self, req: SpuStatusReqVO) -> None: ...

from typing import Annotated

from pydantic import ConfigDict, Field

from framework.common.schemas import BaseDTO
from module_product.definitions.constants.stock_types import (
    AmountFen,
    FulfillmentType,
    Identifier,
    Quantity,
    Version,
)


class ProductStockRespDTO(BaseDTO):
    """成交快照保留买家确认时的版本。"""

    model_config = ConfigDict(frozen=True)
    spu_id: Identifier
    sku_id: Identifier
    spu_version: Version
    product_name: Annotated[str, Field(min_length=1, max_length=128)]
    spec_key: Annotated[str, Field(min_length=1, max_length=120)]
    spec_text: Annotated[str, Field(min_length=1, max_length=512)] | None
    fulfillment_type: FulfillmentType
    quantity: Quantity
    unit_price_fen: AmountFen
    amount_fen: AmountFen

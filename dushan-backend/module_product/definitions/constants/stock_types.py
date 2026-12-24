from typing import Annotated, Literal

from pydantic import AfterValidator, Field

from framework.common.exception import ServiceException
from module_product.definitions.constants.error_code_constants import ErrorCodeConstants as Errors


def _quantity(value: int) -> int:
    if not 1 <= value <= 99:
        raise ServiceException(Errors.STATE_INVALID)
    return value


Identifier = Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]
Version = Annotated[int, Field(strict=True, ge=1)]
Quantity = Annotated[int, Field(strict=True), AfterValidator(_quantity)]
AmountFen = Annotated[int, Field(strict=True, ge=1, le=9_999_999_999)]
FulfillmentType = Literal["MANUAL", "EXPRESS"]

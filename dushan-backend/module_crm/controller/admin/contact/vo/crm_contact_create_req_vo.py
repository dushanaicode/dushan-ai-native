from typing import Annotated

from pydantic import Field, StringConstraints

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO


class CrmContactCreateReqVO(BaseRequestVO):
    customer_id: SnowflakeIdInput
    version: int = Field(strict=True, ge=1, le=2147483647)
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    contact_method: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
    ]

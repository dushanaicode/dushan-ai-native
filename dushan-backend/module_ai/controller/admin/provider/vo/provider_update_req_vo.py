from pydantic import Field

from framework.common.schemas.request import IdReqVO


class ProviderUpdateReqVO(IdReqVO):
    version: int = Field(strict=True, ge=1, le=2147483647)
    name: str = Field(min_length=1, max_length=64)

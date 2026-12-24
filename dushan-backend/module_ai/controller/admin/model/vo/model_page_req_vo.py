from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from framework.common.page import PageQuery


class ModelPageReqVO(PageQuery):
    provider_id: SnowflakeIdInput
    page: int = Field(ge=1, le=2147483647)
    page_size: int = Field(ge=1, le=100)
    name: str | None = Field(default=None, min_length=1, max_length=64)
    status: int | None = Field(default=None, ge=0, le=1)

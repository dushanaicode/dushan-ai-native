from pydantic import Field

from framework.common.contracts import SnowflakeCursorStr, SnowflakeIdStr
from framework.common.schemas import BaseVO


class CategoryRespVO(BaseVO):
    id: SnowflakeIdStr
    parent_id: SnowflakeCursorStr
    name: str
    image_url: str | None
    sort: int
    status: int = Field(description="状态，参见 StatusEnum")
    version: int

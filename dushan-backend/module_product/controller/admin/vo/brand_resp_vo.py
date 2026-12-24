from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class BrandRespVO(BaseVO):
    id: SnowflakeIdStr
    name: str
    logo_url: str | None
    sort: int
    status: int = Field(description="状态，参见 StatusEnum")
    version: int

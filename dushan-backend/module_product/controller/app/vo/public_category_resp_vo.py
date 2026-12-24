from framework.common.contracts import SnowflakeCursorStr, SnowflakeIdStr
from framework.common.schemas import BaseVO


class PublicCategoryRespVO(BaseVO):
    id: SnowflakeIdStr
    parent_id: SnowflakeCursorStr
    name: str
    image_url: str | None
    children: list["PublicCategoryRespVO"]

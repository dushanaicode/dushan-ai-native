from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class PropertyValueRespVO(BaseVO):
    id: SnowflakeIdStr
    name: str

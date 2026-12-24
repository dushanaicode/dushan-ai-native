from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class SpecRespVO(BaseVO):
    property_id: SnowflakeIdStr
    value_id: SnowflakeIdStr
    property_name: str
    value_name: str

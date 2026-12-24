from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class ModelOptionRespVO(BaseVO):
    id: SnowflakeIdStr
    name: str
    provider_name: str

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class ProviderRespVO(BaseVO):
    id: SnowflakeIdStr
    code: str
    name: str
    protocol: str
    base_url: str
    status: int
    version: int
    has_key: bool

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class ModelRespVO(BaseVO):
    id: SnowflakeIdStr
    provider_id: SnowflakeIdStr
    remote_name: str
    name: str
    context_tokens: int
    output_tokens: int
    status: int
    version: int

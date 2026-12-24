from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class CrmContactRespVO(BaseVO):
    id: SnowflakeIdStr
    name: str
    contact_method: str

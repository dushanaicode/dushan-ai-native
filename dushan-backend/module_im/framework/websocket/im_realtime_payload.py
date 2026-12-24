from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class ImRealtimePayload(BaseVO):
    conversation_id: SnowflakeIdStr
    seq: SnowflakeIdStr

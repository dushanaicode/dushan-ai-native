from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from framework.starter_ai.public import RequestId


class TurnKeyReqVO(BaseRequestVO):
    conversation_id: SnowflakeIdInput
    request_id: RequestId

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from framework.starter_ai.public import RequestId


class ConversationCreateReqVO(BaseRequestVO):
    model_id: SnowflakeIdInput
    request_id: RequestId

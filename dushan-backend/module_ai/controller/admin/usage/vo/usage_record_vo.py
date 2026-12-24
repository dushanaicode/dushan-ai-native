from datetime import datetime

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from framework.starter_ai.public import CallState, Count, Meter, RequestId


class UsageRecordVO(BaseVO):
    id: SnowflakeIdStr
    user_id: SnowflakeIdStr
    conversation_id: SnowflakeIdStr
    request_id: RequestId
    model_id: SnowflakeIdStr
    provider_id: SnowflakeIdStr
    step: int = Field(ge=1, le=12)
    create_time: datetime
    elapsed_ms: Count | None
    state: CallState
    meter: Meter
    input_tokens: Count | None
    output_tokens: Count | None
    error_code: int | None

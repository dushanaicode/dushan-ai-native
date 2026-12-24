from datetime import datetime
from typing import Literal

from pydantic import Field, field_serializer

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from framework.starter_ai.public import RequestId

type TurnState = Literal["running", "waiting", "completed", "failed", "cancelled", "unknown"]


class MessageRespVO(BaseVO):
    id: SnowflakeIdStr
    conversation_id: SnowflakeIdStr
    request_id: RequestId
    role: Literal["user", "assistant"]
    text: str = Field(repr=False)
    create_time: datetime
    state: TurnState
    action_id: SnowflakeIdStr | None
    error_code: int | None
    error_text: str | None

    @field_serializer("create_time")
    def to_seconds(self, value: datetime) -> str:
        return value.isoformat(timespec="seconds")

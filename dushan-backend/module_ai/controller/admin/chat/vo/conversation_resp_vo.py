from datetime import datetime

from pydantic import Field, field_serializer

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class ConversationRespVO(BaseVO):
    id: SnowflakeIdStr
    model_id: SnowflakeIdStr
    model_name: str
    title: str | None = Field(max_length=40, repr=False)
    update_time: datetime

    @field_serializer("update_time")
    def to_seconds(self, value: datetime) -> str:
        return value.isoformat(timespec="seconds")

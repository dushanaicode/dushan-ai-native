from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from framework.common.contracts import (
    SnowflakeCursorStr,
    SnowflakeIdInput,
    SnowflakeIdStr,
    SnowflakeReferenceInput,
)
from framework.common.page import PageQuery
from framework.common.schemas import BaseRequestVO, BaseVO

RequestId = Annotated[
    str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
]


class OpenDirectReqVO(BaseRequestVO, validate_by_name=False):
    peer_id: SnowflakeIdInput


class ConversationPageReqVO(PageQuery, validate_by_name=False):
    """只接受线上声明的 page 和 pageSize。"""


class ConversationRespVO(BaseVO):
    conversation_id: SnowflakeIdStr
    peer_id: SnowflakeIdStr
    peer_nickname: str
    last_seq: SnowflakeCursorStr


class MessageListReqVO(BaseRequestVO, validate_by_name=False):
    conversation_id: SnowflakeIdInput
    before_seq: SnowflakeIdInput | None = None
    after_seq: SnowflakeReferenceInput | None = None
    limit: int = Field(default=50, ge=1, le=100)

    @model_validator(mode="after")
    def check_direction(self) -> Self:
        if self.before_seq is not None and self.after_seq is not None:
            raise ValueError("beforeSeq and afterSeq are mutually exclusive")
        return self


class SendResultReqVO(BaseRequestVO, validate_by_name=False):
    request_id: RequestId


class TextReqVO(SendResultReqVO):
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def validate_text(cls, value: str) -> str:
        if not value.strip() or "\0" in value:
            raise ValueError("Invalid message text")
        return value


class SendMessageReqVO(TextReqVO):
    conversation_id: SnowflakeIdInput


class MessageRespVO(BaseVO):
    message_id: SnowflakeIdStr
    seq: SnowflakeIdStr
    sender_id: SnowflakeIdStr
    text: str
    create_time: str = Field(json_schema_extra={"format": "date-time"})


class MessageListRespVO(BaseVO):
    last_seq: SnowflakeCursorStr
    items: list[MessageRespVO]


class SendReceiptRespVO(BaseVO):
    message_id: SnowflakeIdStr
    conversation_id: SnowflakeIdStr
    seq: SnowflakeIdStr
    request_id: RequestId
    create_time: str = Field(json_schema_extra={"format": "date-time"})


AssignmentMode = Literal["claim", "auto"]
AgentCapacity = Annotated[int, Field(strict=True, ge=1, le=100)]
ConfigVersion = Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]


class ImConfigSaveReqVO(BaseRequestVO, validate_by_name=False):
    assignment_mode: AssignmentMode
    max_concurrent_per_agent: AgentCapacity
    version: ConfigVersion


class ImConfigRespVO(BaseVO):
    assignment_mode: AssignmentMode
    max_concurrent_per_agent: AgentCapacity
    version: ConfigVersion

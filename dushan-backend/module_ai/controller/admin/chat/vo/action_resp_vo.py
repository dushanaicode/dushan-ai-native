from datetime import datetime

from pydantic import Field, field_serializer

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from framework.starter_ai.public import (
    ActionState,
    ActionTarget,
    Choice,
    Digest,
    Outcome,
    PreviewField,
    RequestId,
)


class ActionRespVO(BaseVO):
    id: SnowflakeIdStr
    route_key: str
    summary: str
    caution: str | None
    argument_hash: Digest
    definition_hash: Digest
    targets: tuple[ActionTarget, ...] = Field(repr=False)
    target_count: int
    preview: tuple[PreviewField, ...] = Field(repr=False)
    expires_at: datetime
    state: ActionState
    outcome: Outcome | None
    decision: Choice | None
    error_code: int | None
    error_text: str | None
    error_message: str | None = Field(max_length=255, repr=False)
    note: str | None = Field(max_length=255)
    target_request_id: RequestId | None

    @field_serializer("expires_at")
    def to_seconds(self, value: datetime) -> str:
        return value.isoformat(timespec="seconds")

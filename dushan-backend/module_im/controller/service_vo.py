from typing import Annotated, Literal

from pydantic import Field

from framework.common.contracts import SnowflakeIdInput, SnowflakeIdStr
from framework.common.page import PageResult
from framework.common.schemas import BaseRequestVO, BaseVO
from module_im.controller.admin.vo import (
    AgentCapacity,
    AssignmentMode,
    ConfigVersion,
    RequestId,
    SendMessageReqVO,
    SendReceiptRespVO,
    TextReqVO,
)

InitialVersion = Annotated[int, Field(strict=True, ge=0, le=2_147_483_647)]


class MemberTicketReqVO(BaseRequestVO, validate_by_name=False):
    audience: Literal["im-member"]


class EnterReqVO(TextReqVO):
    expected_version: InitialVersion


class ServiceSendReqVO(SendMessageReqVO):
    expected_version: ConfigVersion


class ReplyReqVO(ServiceSendReqVO):
    lease_version: ConfigVersion


class LeaseReqVO(BaseRequestVO, validate_by_name=False):
    lease_version: ConfigVersion


class OnlineReqVO(BaseRequestVO, validate_by_name=False):
    lease_version: InitialVersion


class ActionReqVO(LeaseReqVO):
    conversation_id: SnowflakeIdInput
    expected_version: ConfigVersion
    request_id: RequestId


class TransferReqVO(ActionReqVO):
    target_agent_id: SnowflakeIdInput


class AgentRespVO(BaseVO):
    agent_id: SnowflakeIdStr
    name: str
    remaining: AgentCapacity


class ActionRespVO(BaseVO):
    conversation_id: SnowflakeIdStr
    action: Literal["enter", "reenter", "claim", "transfer", "end"]
    version: ConfigVersion
    request_id: RequestId


class EnterRespVO(ActionRespVO):
    message: SendReceiptRespVO


class SessionRespVO(BaseVO):
    conversation_id: SnowflakeIdStr
    version: ConfigVersion
    round_no: int


class WaitingRespVO(SessionRespVO):
    member_nickname: str | None
    state: Literal["waiting"]
    queue_no: SnowflakeIdStr
    queued_at: str


class ActiveRespVO(SessionRespVO):
    state: Literal["serving"]
    last_seq: SnowflakeIdStr


class ReceptionRespVO(ActiveRespVO):
    member_nickname: str | None
    queue_no: SnowflakeIdStr
    start_kind: Literal["auto", "claim", "transfer"]


class CurrentWaitingRespVO(SessionRespVO):
    state: Literal["waiting"]
    last_seq: SnowflakeIdStr
    ahead_count: int
    has_online_agent: bool


class CurrentServingRespVO(ActiveRespVO):
    agent_name: str


class EndedRespVO(SessionRespVO):
    state: Literal["ended"]
    last_seq: SnowflakeIdStr


Current = CurrentWaitingRespVO | CurrentServingRespVO | EndedRespVO


class ShiftRespVO(BaseVO):
    accepting: bool
    lease_until: str | None
    lease_version: InitialVersion
    assignment_mode: AssignmentMode
    max_concurrent_per_agent: AgentCapacity
    active_count: int


class WorkbenchRespVO(ShiftRespVO):
    waiting: PageResult[WaitingRespVO]
    serving: PageResult[ReceptionRespVO]


class HistoryItem(BaseVO):
    id: SnowflakeIdStr
    seq: SnowflakeIdStr
    created_at: str = Field(json_schema_extra={"format": "date-time"})


class ServiceTextRespVO(HistoryItem):
    kind: Literal["text"]
    sender_domain: Literal["member", "admin"]
    sender_name: str | None
    text: str


class EventRespVO(HistoryItem):
    kind: Literal["system"]
    event_type: Literal["enter", "claim", "auto", "transfer", "end", "reenter", "requeue"]
    round_no: int
    from_name: str | None
    to_name: str | None


class ServiceHistoryRespVO(BaseVO):
    version: ConfigVersion
    last_seq: SnowflakeIdStr
    items: list[ServiceTextRespVO | EventRespVO]

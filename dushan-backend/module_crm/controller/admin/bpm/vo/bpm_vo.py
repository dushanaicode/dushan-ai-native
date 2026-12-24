from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StringConstraints, field_serializer

from framework.common.contracts import SnowflakeIdInput, SnowflakeIdStr
from framework.common.page import PageQuery
from framework.common.schemas import BaseRequestVO, BaseVO

RequestId = Annotated[
    str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
]
InstanceStatus = Literal["RUNNING", "APPROVED", "REJECTED", "WITHDRAWN", "TERMINATED"]
TaskStatus = Literal["PENDING", "APPROVED", "REJECTED", "CANCELLED"]
Opinion = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Group = Annotated[list[SnowflakeIdInput], Field(max_length=100)]


class RuleQueryVO(BaseRequestVO):
    model_config = ConfigDict(validate_by_name=False)

    biz_type: Literal["CRM_RECEIVABLE_SETTLE"]


class RuleVO(RuleQueryVO):
    version: int = Field(strict=True, ge=1, le=2_147_483_647)
    enabled: bool = Field(strict=True)
    first_user_ids: Group
    threshold_fen: Annotated[int, Field(strict=True, ge=1, le=9_999_999_999)] | None
    second_user_ids: Group
    cc_user_ids: Group

    @field_serializer("first_user_ids", "second_user_ids", "cc_user_ids", when_used="json")
    def write_ids(self, value: list[int]) -> list[str]:
        return [str(uid) for uid in value]


class ApprovalPageReqVO(PageQuery):
    model_config = ConfigDict(validate_by_name=False)

    entry_no: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,36}$")] | None = None


class DonePageReqVO(ApprovalPageReqVO):
    task_status: Literal["APPROVED", "REJECTED"] | None = None


class MinePageReqVO(ApprovalPageReqVO):
    status: InstanceStatus | None = None
    request_id: RequestId | None = None


class InstanceReqVO(BaseRequestVO):
    model_config = ConfigDict(validate_by_name=False)

    instance_id: SnowflakeIdInput


class TerminateReqVO(InstanceReqVO):
    reason: Opinion = Field(description="终止原因")


class ApproveReqVO(BaseRequestVO):
    model_config = ConfigDict(validate_by_name=False)

    task_id: SnowflakeIdInput
    opinion: Opinion | None


class RejectReqVO(BaseRequestVO):
    model_config = ConfigDict(validate_by_name=False)

    task_id: SnowflakeIdInput
    opinion: Opinion


class ActionRespVO(BaseVO):
    instance_id: SnowflakeIdStr
    status: InstanceStatus
    current_step: int | None


class InstanceRespVO(ActionRespVO):
    biz_type: str
    receivable_id: SnowflakeIdStr
    entry_no: str
    customer_id: SnowflakeIdStr
    customer_name: str
    title: str
    amount_fen: int
    due_date: date
    starter_id: SnowflakeIdStr
    starter_name: str | None
    started_at: datetime
    finished_at: datetime | None


class TaskRespVO(InstanceRespVO):
    task_id: SnowflakeIdStr
    step_no: int
    task_status: TaskStatus
    assigned_at: datetime
    handled_at: datetime | None
    opinion: str | None


class MineRespVO(InstanceRespVO):
    request_id: str
    can_withdraw: bool


class CcRespVO(InstanceRespVO):
    cc_id: SnowflakeIdStr
    copied_at: datetime


class AssigneeRespVO(BaseVO):
    user_id: SnowflakeIdStr
    display_name: str | None
    task_status: TaskStatus | None
    assigned_at: datetime | None
    finished_at: datetime | None
    opinion: str | None


class StepRespVO(BaseVO):
    step_no: int
    assignees: list[AssigneeRespVO]


class DetailRespVO(InstanceRespVO):
    rule_version: int
    threshold_fen: int | None
    needs_second: bool
    steps: list[StepRespVO]
    copied_at: datetime | None
    end_by: SnowflakeIdStr | None
    end_reason: str | None
    my_task_id: SnowflakeIdStr | None
    can_approve: bool
    can_reject: bool
    can_withdraw: bool

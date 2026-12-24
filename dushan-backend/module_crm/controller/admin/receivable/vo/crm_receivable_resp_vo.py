from datetime import date, datetime
from typing import Literal

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class CrmReceivableRespVO(BaseVO):
    id: SnowflakeIdStr
    customer_id: SnowflakeIdStr
    customer_name: str
    entry_no: str
    title: str
    amount_fen: int
    due_date: date
    state: Literal["OPEN", "RECEIVED", "VOID"]
    closed_at: datetime | None
    overdue: bool
    approval_enabled: bool
    approval_rule_version: int
    approving: bool
    approval_instance_id: SnowflakeIdStr | None
    can_view_approval: bool


class CrmReceivableSubmittedRespVO(BaseVO):
    result: Literal["SUBMITTED"]
    instance_id: SnowflakeIdStr

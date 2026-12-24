from typing import Annotated

from pydantic import Field, StringConstraints

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from module_crm.controller.admin.calendar_date import CalendarDate


class CrmFollowUpCreateReqVO(BaseRequestVO):
    customer_id: SnowflakeIdInput
    version: int = Field(strict=True, ge=1, le=2147483647)
    content: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ] = Field(description="跟进内容")
    next_follow_date: CalendarDate | None

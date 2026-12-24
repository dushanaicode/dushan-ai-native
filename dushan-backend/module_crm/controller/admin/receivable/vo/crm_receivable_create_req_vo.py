from typing import Annotated

from pydantic import Field, StringConstraints

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from module_crm.controller.admin.calendar_date import CalendarDate


class CrmReceivableCreateReqVO(BaseRequestVO):
    customer_id: SnowflakeIdInput
    entry_no: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,36}$")]
    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
    ] = Field(description="应收款标题")
    amount_fen: int = Field(strict=True, ge=1, le=9_999_999_999)
    due_date: CalendarDate

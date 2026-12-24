from typing import Literal

from pydantic import Field

from framework.common.page import PageQuery


class CrmCustomerPageReqVO(PageQuery):
    name: str | None = Field(default=None, max_length=128)
    stage: Literal["LEAD", "CUSTOMER"] | None = None
    due: Literal["pending", "overdue", "today", "future"] | None = None

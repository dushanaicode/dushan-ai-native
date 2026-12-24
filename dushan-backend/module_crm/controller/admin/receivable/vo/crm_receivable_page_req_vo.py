from typing import Annotated, Literal

from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from framework.common.page import PageQuery


class CrmReceivablePageReqVO(PageQuery):
    customer_id: SnowflakeIdInput | None = None
    entry_no: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,36}$")] | None = None
    state: Literal["OPEN", "RECEIVED", "VOID"] | None = None

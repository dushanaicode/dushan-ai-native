from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO


class CrmCustomerConvertReqVO(BaseRequestVO):
    id: SnowflakeIdInput
    version: int = Field(strict=True, ge=1, le=2147483647)

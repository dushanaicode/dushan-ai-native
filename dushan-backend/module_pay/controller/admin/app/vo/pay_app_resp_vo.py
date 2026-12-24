from pydantic import Field, StrictInt

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_pay.definitions.constants.pay_types import AppCode, Version


class PayAppRespVO(BaseVO):
    id: SnowflakeIdStr
    app_code: AppCode
    name: str = Field(min_length=1, max_length=64)
    status: StrictInt = Field(ge=0, le=1, description="状态，参见 StatusEnum")
    version: Version

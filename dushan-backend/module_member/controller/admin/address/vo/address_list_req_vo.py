from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO


class AddressListReqVO(BaseRequestVO):
    """管理后台 - 按会员编号查询收件地址列表 Request VO。"""

    user_id: Annotated[SnowflakeIdInput, Field(..., description="会员用户编号")]

from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class AddressRespVO(BaseVO):
    """管理后台 - 会员收件地址 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="收件地址编号")]
    name: Annotated[str, Field(..., description="收件人名称")]
    mobile: Annotated[str, Field(..., description="手机号")]
    area_id: Annotated[int, Field(..., description="地区编号")]
    area_name: Annotated[str | None, Field(default=None, description="地区全称")]
    detail_address: Annotated[str, Field(..., description="收件详细地址")]
    default_status: Annotated[bool, Field(..., description="是否默认地址")]
    create_time: Annotated[datetime, Field(..., description="创建时间")]

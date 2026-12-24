from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseVO


class MemberUserOnlineDeviceRespVO(BaseVO):
    """管理后台 - 会员在线会话。"""

    family_id: Annotated[str, Field(description="会话族编号")]
    device_name: Annotated[str | None, Field(description="设备名称")]
    client_id: Annotated[str, Field(description="客户端编号")]
    ipaddr: Annotated[str | None, Field(description="IP 地址")]
    login_time: Annotated[datetime, Field(description="登录时间")]

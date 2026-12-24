from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class AppMemberOnlineDeviceRespVO(BaseVO):
    """用户 App - 会员在线设备信息 Response VO。"""

    token_id: Annotated[SnowflakeIdStr, Field(..., description="会话记录编号")]
    device_name: Annotated[str | None, Field(default=None, description="设备名称")]
    ip_address: Annotated[str | None, Field(default=None, description="IP 地址")]
    login_location: Annotated[str | None, Field(default=None, description="登录地点")]
    browser: Annotated[str | None, Field(default=None, description="浏览器")]
    os: Annotated[str | None, Field(default=None, description="操作系统")]
    login_time: Annotated[datetime | None, Field(default=None, description="登录时间")]
    online: Annotated[bool, Field(..., description="是否在线")]
    is_current: Annotated[bool, Field(..., description="是否为当前设备")]

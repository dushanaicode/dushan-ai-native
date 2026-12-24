from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class MemberSignInConfigRespVO(BaseVO):
    """管理后台 - 签到规则 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="编号")]
    day: Annotated[int, Field(..., description="签到第几天")]
    point: Annotated[int, Field(..., description="奖励积分")]
    experience: Annotated[int, Field(..., description="奖励经验")]
    status: Annotated[int, Field(..., description="状态，参见 StatusEnum")]
    create_time: Annotated[datetime, Field(..., description="创建时间")]

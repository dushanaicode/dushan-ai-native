from datetime import date, datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class MemberSignInRecordRespVO(BaseVO):
    """管理后台 - 签到记录 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="编号")]
    user_id: Annotated[SnowflakeIdStr, Field(..., description="会员用户编号")]
    nickname: Annotated[str | None, Field(default=None, description="会员昵称")]
    day: Annotated[int, Field(..., description="连续第几天签到")]
    sign_date: Annotated[date, Field(..., description="签到日期")]
    point: Annotated[int, Field(..., description="签到获得积分")]
    experience: Annotated[int, Field(..., description="签到获得经验")]
    create_time: Annotated[datetime, Field(..., description="签到时间")]

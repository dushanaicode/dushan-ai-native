from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseVO


class AppMemberSignInRecordRespVO(BaseVO):
    """用户 App - 签到记录 Response VO。"""

    day: Annotated[int, Field(..., description="连续第几天签到")]
    point: Annotated[int, Field(..., description="签到获得积分")]
    experience: Annotated[int, Field(..., description="签到获得经验")]
    create_time: Annotated[datetime, Field(..., description="签到时间")]

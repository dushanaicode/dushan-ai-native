from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseVO


class AppMemberSignInRecordSummaryRespVO(BaseVO):
    """用户 App - 个人签到统计 Response VO。"""

    total_day: Annotated[int, Field(..., description="总签到天数")]
    continuous_day: Annotated[int, Field(..., description="连续签到天数")]
    today_sign_in: Annotated[bool, Field(..., description="今日是否已签到")]

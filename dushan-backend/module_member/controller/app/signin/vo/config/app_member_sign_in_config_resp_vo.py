from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseVO


class AppMemberSignInConfigRespVO(BaseVO):
    """用户 App - 签到规则 Response VO。"""

    day: Annotated[int, Field(..., description="签到第几天")]
    point: Annotated[int, Field(..., description="奖励积分")]

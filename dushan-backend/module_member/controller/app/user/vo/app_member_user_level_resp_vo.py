from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class AppMemberUserLevelRespVO(BaseVO):
    """用户 App - 会员等级概要 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="等级编号")]
    name: Annotated[str, Field(..., description="等级名称")]
    level: Annotated[int, Field(..., description="等级序号")]
    icon: Annotated[str | None, Field(default=None, description="等级图标")]

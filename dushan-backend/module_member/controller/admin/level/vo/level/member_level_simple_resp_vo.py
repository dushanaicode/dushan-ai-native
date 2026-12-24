from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class MemberLevelSimpleRespVO(BaseVO):
    """管理后台 - 会员等级精简 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="编号")]
    name: Annotated[str, Field(..., description="等级名称")]
    icon: Annotated[str | None, Field(default=None, description="等级图标")]

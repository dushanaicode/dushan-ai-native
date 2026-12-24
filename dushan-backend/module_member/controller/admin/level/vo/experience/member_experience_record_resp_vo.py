from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class MemberExperienceRecordRespVO(BaseVO):
    """管理后台 - 会员经验记录 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="编号")]
    user_id: Annotated[SnowflakeIdStr, Field(..., description="会员用户编号")]
    nickname: Annotated[str | None, Field(default=None, description="会员昵称")]
    biz_id: Annotated[str, Field(..., description="业务编号")]
    biz_type: Annotated[int, Field(..., description="业务类型，参见 MemberExperienceBizTypeEnum")]
    title: Annotated[str, Field(..., description="标题")]
    description: Annotated[str, Field(..., description="描述")]
    experience: Annotated[int, Field(..., description="变动经验")]
    total_experience: Annotated[int, Field(..., description="变更后的总经验")]
    create_time: Annotated[datetime, Field(..., description="创建时间")]

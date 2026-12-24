from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class MemberLevelRecordRespVO(BaseVO):
    """管理后台 - 会员等级记录 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="编号")]
    user_id: Annotated[SnowflakeIdStr, Field(..., description="会员用户编号")]
    nickname: Annotated[str | None, Field(default=None, description="会员昵称")]
    level_id: Annotated[
        SnowflakeIdStr | None, Field(default=None, description="等级编号，取消等级时为空")
    ]
    level: Annotated[int, Field(..., description="会员等级序号")]
    discount_percent: Annotated[int, Field(..., description="享受折扣百分比")]
    experience: Annotated[int, Field(..., description="本次变动或目标等级经验")]
    user_experience: Annotated[int, Field(..., description="变更后会员总经验")]
    remark: Annotated[str | None, Field(default=None, description="备注原因")]
    description: Annotated[str, Field(..., description="变更描述")]
    create_time: Annotated[datetime, Field(..., description="创建时间")]

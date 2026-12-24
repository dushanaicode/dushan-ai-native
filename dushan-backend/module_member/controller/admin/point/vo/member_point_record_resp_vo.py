from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class MemberPointRecordRespVO(BaseVO):
    """管理后台 - 会员积分记录 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="编号")]
    user_id: Annotated[SnowflakeIdStr, Field(..., description="会员用户编号")]
    nickname: Annotated[str | None, Field(default=None, description="会员昵称")]
    biz_id: Annotated[str, Field(..., description="业务编码")]
    biz_type: Annotated[int, Field(..., description="业务类型，参见 MemberPointBizTypeEnum")]
    action: Annotated[int, Field(..., description="积分动作，参见 MemberPointActionEnum")]
    title: Annotated[str, Field(..., description="积分标题")]
    description: Annotated[str | None, Field(default=None, description="积分描述")]
    point: Annotated[int, Field(..., description="变动积分")]
    total_point: Annotated[int, Field(..., description="变动后的积分余额")]
    expire_time: Annotated[datetime | None, Field(default=None, description="过期时间（UTC）")]
    remaining_point: Annotated[int, Field(..., description="剩余可用积分")]
    create_time: Annotated[datetime, Field(..., description="发生时间")]

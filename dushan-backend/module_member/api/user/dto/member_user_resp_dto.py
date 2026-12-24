from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseDTO


class MemberUserRespDTO(BaseDTO):
    """会员用户跨模块 Response DTO。"""

    id: Annotated[int, Field(..., description="会员编号")]
    nickname: Annotated[str | None, Field(default=None, description="会员昵称")]
    status: Annotated[int, Field(..., description="状态，参见 StatusEnum")]
    avatar: Annotated[str | None, Field(default=None, description="会员头像")]
    mobile: Annotated[str | None, Field(default=None, description="手机号码")]
    email: Annotated[str | None, Field(default=None, description="邮箱")]
    create_time: Annotated[datetime | None, Field(default=None, description="创建时间")]
    level_id: Annotated[int | None, Field(default=None, description="会员等级编号")]
    group_id: Annotated[int | None, Field(default=None, description="会员分组编号")]
    point: Annotated[int, Field(default=0, description="积分余额")]
    experience: Annotated[int, Field(default=0, description="会员经验")]
    tag_ids: Annotated[list[str], Field(default_factory=list, description="会员标签编号列表")]

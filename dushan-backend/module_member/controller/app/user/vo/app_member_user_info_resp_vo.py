from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_member.controller.app.user.vo.app_member_user_level_resp_vo import (
    AppMemberUserLevelRespVO,
)


class AppMemberUserInfoRespVO(BaseVO):
    """用户 App - 会员个人基本信息 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="会员编号")]
    nickname: Annotated[str | None, Field(default=None, description="会员昵称")]
    avatar: Annotated[str | None, Field(default=None, description="会员头像")]
    mobile: Annotated[str | None, Field(default=None, description="手机号码")]
    email: Annotated[str | None, Field(default=None, description="邮箱")]
    sex: Annotated[int | None, Field(default=None, description="性别，参见 CommonSexEnum")]
    point: Annotated[int, Field(default=0, description="积分余额")]
    experience: Annotated[int, Field(default=0, description="会员经验")]
    level: Annotated[AppMemberUserLevelRespVO | None, Field(default=None, description="会员等级")]

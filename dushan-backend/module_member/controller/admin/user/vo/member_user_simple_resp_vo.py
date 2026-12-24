from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from framework.common.security import DesensitizedMobile


class MemberUserSimpleRespVO(BaseVO):
    """管理后台 - 会员用户精简选择 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="会员编号")]
    nickname: Annotated[str | None, Field(default=None, description="会员昵称")]
    mobile: Annotated[DesensitizedMobile | None, Field(default=None, description="脱敏手机号码")]
    status: Annotated[int, Field(..., description="状态，参见 StatusEnum")]

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseDTO


class MemberAuthSubjectDTO(BaseDTO):
    """会员认证主体投影 DTO。"""

    id: Annotated[int, Field(..., description="会员用户编号")]
    status: Annotated[int, Field(..., description="账号状态，参见 StatusEnum")]
    credential_revision: Annotated[int, Field(..., description="凭据版本")]
    nickname: Annotated[str | None, Field(default=None, description="会员昵称")]
    avatar: Annotated[str | None, Field(default=None, description="会员头像")]
    mobile: Annotated[str | None, Field(default=None, description="会员手机号")]

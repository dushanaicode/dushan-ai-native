from __future__ import annotations

from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseDTO


class MemberRecipientDTO(BaseDTO):
    """会员通知收件人投影 DTO。"""

    id: Annotated[int, Field(..., description="会员用户编号")]
    username: Annotated[str | None, Field(default=None, description="会员用户名")]
    nickname: Annotated[str | None, Field(default=None, description="会员昵称")]
    mobile: Annotated[str | None, Field(default=None, description="会员手机号")]
    email: Annotated[str | None, Field(default=None, description="会员邮箱")]
    status: Annotated[int, Field(..., description="账号状态，参见 StatusEnum")]

from typing import Annotated, Any

from pydantic import Field

from framework.common.schemas import BaseBO


class MemberIdentityBindBO(BaseBO):
    """会员身份凭证绑定业务参数。"""

    user_id: Annotated[int, Field(..., description="会员用户编号")]
    identity_type: Annotated[
        int, Field(..., description="身份凭证类型，参见 MemberIdentityTypeEnum")
    ]
    identifier: Annotated[str, Field(..., min_length=1, max_length=128, description="身份唯一标识")]
    verified: Annotated[bool, Field(default=False, description="是否已验证")]
    extra: Annotated[dict[str, Any] | None, Field(default=None, description="扩展信息")]

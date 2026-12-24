from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseVO
from framework.common.security import DesensitizedMobile


class MemberUserIdentityRespVO(BaseVO):
    """管理后台 - 已绑定的会员身份，仅手机号允许返回脱敏标识。"""

    identity_type: Annotated[int, Field(..., description="凭证类型，参见 MemberIdentityTypeEnum")]
    mobile: Annotated[DesensitizedMobile | None, Field(..., description="脱敏手机号")]
    verified: Annotated[bool, Field(..., description="是否已验证")]


class MemberUserCredentialsRespVO(BaseVO):
    """管理后台 - 会员登录凭证概览。"""

    password_set: Annotated[bool, Field(..., description="是否已设置密码")]
    identities: Annotated[list[MemberUserIdentityRespVO], Field(..., description="已绑定身份")]

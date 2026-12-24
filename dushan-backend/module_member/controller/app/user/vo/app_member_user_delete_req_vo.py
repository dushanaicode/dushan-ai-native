from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseRequestVO


class AppMemberUserDeleteReqVO(BaseRequestVO):
    """用户 App - 申请注销账号。"""

    code: Annotated[str, Field(pattern=r"^[0-9]{4,6}$", description="手机验证码")]

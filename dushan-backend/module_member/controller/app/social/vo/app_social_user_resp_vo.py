from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseVO


class AppSocialUserRespVO(BaseVO):
    """用户 App - 社交绑定信息 Response VO。"""

    openid: Annotated[str | None, Field(default=None, description="社交用户的 openid")]
    nickname: Annotated[str | None, Field(default=None, description="社交用户的昵称")]
    avatar: Annotated[str | None, Field(default=None, description="社交用户的头像")]

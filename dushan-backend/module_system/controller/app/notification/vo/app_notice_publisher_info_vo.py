from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseVO


class AppNoticePublisherInfoVO(BaseVO):
    """用户 App - 站内信发布人信息 VO"""

    nickname: Annotated[str | None, Field(None, description="发布人昵称")]
    avatar: Annotated[str | None, Field(None, description="发布人头像")]

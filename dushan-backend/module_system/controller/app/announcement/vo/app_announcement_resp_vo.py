from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class AppAnnouncementRespVO(BaseVO):
    """用户 App - 通知公告 Response VO"""

    id: Annotated[SnowflakeIdStr, Field(..., description="公告编号")]
    title: Annotated[str, Field(..., description="公告标题")]
    content: Annotated[str, Field(..., description="公告内容")]
    status: Annotated[int, Field(..., description="状态，参见 AnnouncementStatusEnum")]
    is_top: Annotated[bool, Field(..., description="是否置顶")]
    sort: Annotated[int, Field(..., description="排序序号")]
    category: Annotated[int, Field(..., description="类别，参见 AnnouncementCategoryEnum")]
    publish_time: Annotated[datetime | None, Field(None, description="发布时间")]
    expire_time: Annotated[datetime | None, Field(None, description="过期时间")]
    publisher: Annotated[str, Field(..., description="发布人")]
    create_time: Annotated[datetime, Field(..., description="创建时间")]

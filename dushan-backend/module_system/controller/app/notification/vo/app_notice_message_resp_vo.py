from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_system.controller.app.notification.vo.app_notice_publisher_info_vo import (
    AppNoticePublisherInfoVO,
)


class AppNoticeMessageRespVO(BaseVO):
    """用户 App - 我的站内信 Response VO"""

    id: Annotated[SnowflakeIdStr, Field(..., description="消息编号")]
    user_id: Annotated[SnowflakeIdStr, Field(..., description="用户编号")]
    user_type: Annotated[int, Field(..., description="用户类型，参见 UserTypeEnum")]
    notice_id: Annotated[SnowflakeIdStr, Field(..., description="关联的通知编号")]
    notice_title: Annotated[str, Field(..., description="通知标题")]
    notice_content: Annotated[str | None, Field(None, description="通知内容")]
    notice_type: Annotated[int, Field(..., description="通知类型")]
    read_status: Annotated[bool, Field(..., description="是否已读")]
    read_time: Annotated[datetime | None, Field(None, description="阅读时间")]
    create_time: Annotated[datetime, Field(..., description="创建时间")]
    publisher_info: Annotated[
        AppNoticePublisherInfoVO | None, Field(None, description="发布人信息")
    ]

from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseDTO
from module_system.framework.notification.model.notice_publisher_info_dto import (
    NoticePublisherInfoDTO,
)


class NotificationDispatchContext(BaseDTO):
    """一次通知分发任务的显式上下文。"""

    notice_log_id: Annotated[int | None, Field(None, description="通知日志 ID")]
    publisher_info: Annotated[
        NoticePublisherInfoDTO | None, Field(None, description="发布者信息快照")
    ]
    skipped_user_ids: Annotated[
        set[int], Field(default_factory=set, description="分发前已跳过的用户 ID")
    ]
    skip_reasons: Annotated[list[str], Field(default_factory=list, description="分发前跳过原因")]

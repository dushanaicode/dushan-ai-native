from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from module_system.dal.dataobject.notification.notice_do import NoticeDO
from module_system.framework.notification.model.notification_dispatch_context import (
    NotificationDispatchContext,
)
from module_system.framework.notification.model.notification_dispatch_result import (
    NotificationDispatchResult,
)
from module_system.framework.notification.model.notification_recipient import NotificationRecipient


@runtime_checkable
class NotificationDispatchService(Protocol):
    """
    通知处理器编排器接口
    负责根据通知的渠道配置，调度一个或多个渠道处理器来完成发送任务。
    """

    def validate_channels(self, channels: Sequence[str] | None) -> list[str]:
        """校验通知渠道非空、不重复且均已注册对应渠道处理器。"""
        ...

    async def send_notification(
        self,
        notice: NoticeDO,
        users: list[NotificationRecipient],
        dispatch_context: NotificationDispatchContext | None = None,
    ) -> NotificationDispatchResult:
        """创建站内信、提交渠道并记录结果，返回各维度的推送汇总结果。"""
        ...

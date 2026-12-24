from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseDTO
from module_system.framework.notification.model.notification_channel_result import (
    NotificationChannelResult,
)


class NotificationDispatchResult(BaseDTO):
    """一次通知分发在所有渠道上的按人汇总结果。"""

    total_count: Annotated[int, Field(..., description="总收件人数")]
    delivered_user_ids: Annotated[
        set[int], Field(default_factory=set, description="至少在一个渠道已受理的用户 ID")
    ]
    success_user_ids: Annotated[
        set[int], Field(default_factory=set, description="任一渠道已受理的用户 ID（按人计一次）")
    ]
    final_delivered_user_ids: Annotated[
        set[int], Field(default_factory=set, description="至少在一个渠道已确认最终送达的用户 ID")
    ]
    partial_failed_user_ids: Annotated[
        set[int],
        Field(
            default_factory=set, description="至少一个渠道已受理但其余渠道存在失败或未知的用户 ID"
        ),
    ]
    partial_skipped_user_ids: Annotated[
        set[int],
        Field(default_factory=set, description="至少一个渠道已受理且其余渠道存在跳过的用户 ID"),
    ]
    skipped_user_ids: Annotated[
        set[int], Field(default_factory=set, description="所有渠道均未受理且仅被跳过的用户 ID")
    ]
    failed_user_ids: Annotated[
        set[int],
        Field(default_factory=set, description="所有渠道均未受理且存在明确失败的用户 ID"),
    ]
    unknown_user_ids: Annotated[
        set[int], Field(default_factory=set, description="存在渠道受理或执行结果未知的用户 ID")
    ]
    skip_reasons: Annotated[list[str], Field(default_factory=list, description="跳过原因摘要")]
    failure_reasons: Annotated[list[str], Field(default_factory=list, description="失败原因摘要")]
    channel_results: Annotated[
        list[NotificationChannelResult],
        Field(default_factory=list, description="各渠道独立分发结果"),
    ]
    retry_targets_by_channel: Annotated[
        dict[str, set[int]],
        Field(default_factory=dict, description="按渠道归类的可安全重试用户 ID（仅含明确未受理）"),
    ]

    @property
    def success_count(self) -> int:
        """统计至少被一个渠道受理的人数（按人计一次）。"""
        return len(self.success_user_ids)

    @property
    def final_delivered_count(self) -> int:
        """统计至少被一个渠道确认最终送达的人数。"""
        return len(self.final_delivered_user_ids)

    @property
    def partial_fail_count(self) -> int:
        """统计部分渠道受理、其余渠道失败或未知的人数。"""
        return len(self.partial_failed_user_ids)

    @property
    def partial_skipped_count(self) -> int:
        """统计部分渠道受理、其余渠道跳过的人数。"""
        return len(self.partial_skipped_user_ids)

    @property
    def skipped_count(self) -> int:
        """统计整人全部跳过的人数。"""
        return len(self.skipped_user_ids)

    @property
    def unknown_count(self) -> int:
        """统计存在渠道结果未知的人数。"""
        return len(self.unknown_user_ids)

    @property
    def unaccepted_fail_count(self) -> int:
        """统计所有渠道均未受理且明确失败的人数。"""
        return len(self.failed_user_ids)

    @property
    def fail_count(self) -> int:
        """统计存在失败或结果未知的人数（含全部未受理失败、部分失败与结果未知）。"""
        return len(self.failed_user_ids | self.partial_failed_user_ids | self.unknown_user_ids)

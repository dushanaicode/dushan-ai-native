from collections.abc import Collection
from typing import Annotated

from pydantic import Field
from pydantic.json_schema import SkipJsonSchema

from framework.common.exception import FieldError
from framework.common.schemas import BaseDTO


class NotificationChannelResult(BaseDTO):
    """单个通知渠道的用户级分发结果。"""

    channel_code: Annotated[str, Field(..., description="通知渠道编码")]
    success_user_ids: Annotated[
        set[int], Field(default_factory=set, description="本渠道已受理的用户 ID")
    ]
    final_delivered_user_ids: Annotated[
        set[int], Field(default_factory=set, description="本渠道已确认最终送达的用户 ID")
    ]
    failed_user_ids: Annotated[
        set[int], Field(default_factory=set, description="本渠道明确未受理失败的用户 ID")
    ]
    skipped_user_ids: Annotated[
        set[int], Field(default_factory=set, description="跳过发送的用户 ID")
    ]
    unknown_user_ids: Annotated[
        set[int], Field(default_factory=set, description="本渠道受理或执行结果未知的用户 ID")
    ]
    skip_reasons: Annotated[list[str], Field(default_factory=list, description="跳过原因摘要")]
    failure_reasons: Annotated[
        list[str], Field(default_factory=list, description="失败或跳过原因摘要")
    ]

    # 渠道预校验的业务提示仅在管理端响应中翻译，不写入渠道日志或消息。
    failure_detail: SkipJsonSchema[FieldError | None] = Field(default=None, exclude=True)

    @property
    def success_count(self) -> int:
        """统计通知渠道已受理的用户数量。"""
        return len(self.success_user_ids)

    @property
    def final_delivered_count(self) -> int:
        """统计通知渠道已确认最终送达的用户数量。"""
        return len(self.final_delivered_user_ids)

    @property
    def skipped_count(self) -> int:
        """统计通知渠道跳过的用户数量。"""
        return len(self.skipped_user_ids)

    @property
    def fail_count(self) -> int:
        """统计通知渠道明确失败的用户数量，不含因缺少联系方式而跳过的用户。"""
        return len(self.failed_user_ids)

    @property
    def unknown_count(self) -> int:
        """统计通知渠道结果未知的用户数量。"""
        return len(self.unknown_user_ids)

    @property
    def unsuccessful_user_ids(self) -> set[int]:
        """合并通知渠道跳过、明确失败和结果未知的用户编号。"""
        return self.failed_user_ids | self.skipped_user_ids | self.unknown_user_ids

    @classmethod
    def skipped(
        cls, channel_code: str, user_ids: Collection[int], reason: str
    ) -> "NotificationChannelResult":
        """构造通知渠道跳过结果。"""
        return cls(
            channel_code=channel_code,
            skipped_user_ids=set(user_ids),
            skip_reasons=[reason],
            failure_reasons=[reason],
        )

    @classmethod
    def failed(
        cls, channel_code: str, user_ids: Collection[int], reason: str
    ) -> "NotificationChannelResult":
        """构造通知渠道明确失败结果。"""
        return cls(
            channel_code=channel_code, failed_user_ids=set(user_ids), failure_reasons=[reason]
        )

    @classmethod
    def unknown(
        cls, channel_code: str, user_ids: Collection[int], reason: str
    ) -> "NotificationChannelResult":
        """构造通知渠道结果未知对象，禁止按确定未受理自动重试。"""
        return cls(
            channel_code=channel_code, unknown_user_ids=set(user_ids), failure_reasons=[reason]
        )

from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class NoticeSendChannelRespVO(BaseVO):
    """管理后台 - 系统通知单渠道推送摘要 Response VO"""

    channel_code: Annotated[str, Field(..., description="通知渠道编码")]
    success_count: Annotated[int, Field(0, description="本渠道已受理人数")]
    final_delivered_count: Annotated[int, Field(0, description="本渠道已确认最终送达人数")]
    skipped_count: Annotated[int, Field(0, description="本渠道跳过人数")]
    fail_count: Annotated[int, Field(0, description="本渠道明确失败人数")]
    unknown_count: Annotated[int, Field(0, description="本渠道结果未知人数")]
    retry_user_ids: Annotated[
        list[SnowflakeIdStr],
        Field(default_factory=list, description="本渠道可安全重试的用户编号列表"),
    ]
    skip_reasons: Annotated[
        list[str], Field(default_factory=list, description="本渠道跳过原因摘要")
    ]
    failure_reasons: Annotated[
        list[str], Field(default_factory=list, description="本渠道失败原因摘要")
    ]


class NoticeSendRespVO(BaseVO):
    """管理后台 - 系统通知定向推送摘要 Response VO"""

    notice_log_id: Annotated[SnowflakeIdStr, Field(..., description="推送日志编号")]
    total_count: Annotated[int, Field(..., description="推送总人数")]
    success_count: Annotated[int, Field(..., description="已受理人数（任一渠道受理即按人计一次）")]
    skipped_count: Annotated[int, Field(..., description="全部跳过人数")]
    fail_count: Annotated[int, Field(..., description="存在失败或结果未知的人数")]
    final_delivered_count: Annotated[int, Field(0, description="已确认最终送达人数")]
    partial_fail_count: Annotated[
        int, Field(0, description="部分渠道受理但其余渠道存在失败或未知的人数")
    ]
    partial_skipped_count: Annotated[
        int, Field(0, description="部分渠道受理且其余渠道存在跳过的人数")
    ]
    unknown_count: Annotated[int, Field(0, description="存在渠道受理或执行结果未知的人数")]
    channel_results: Annotated[
        list[NoticeSendChannelRespVO],
        Field(default_factory=list, description="各渠道独立推送摘要列表"),
    ]

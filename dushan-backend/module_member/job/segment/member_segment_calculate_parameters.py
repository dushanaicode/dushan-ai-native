from pydantic import Field

from framework.common.schemas import BaseBO


class MemberSegmentCalculateParameters(BaseBO):
    """会员动态分群计算任务参数。"""

    segment_id: int | None = Field(
        default=None, gt=0, description="指定分群编号；为空时计算全部启用分群"
    )
    incremental: bool = Field(
        default=False, description="是否增量计算；缓存缺失或未曾计算时自动回退全量"
    )

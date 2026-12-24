from pydantic import Field

from framework.common.schemas import BaseBO


class MemberSegmentCalculateResultBO(BaseBO):
    """会员动态分群计算结果内部业务对象。"""

    total_segments: int = Field(default=0, ge=0, description="本次待计算分群总数")
    calculated_segments: int = Field(default=0, ge=0, description="本次已完成计算的分群数")
    total_matched_users: int = Field(default=0, ge=0, description="本次累计匹配会员人次")
    mode: str = Field(default="full", description="本次计算模式（full 或 incremental）")

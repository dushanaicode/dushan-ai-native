from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Index, Integer, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.common.enums import StatusEnum
from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class MemberSegmentDO(BaseDO):
    """会员动态分群表 DO。"""

    __tablename__ = "member_segment"
    __table_args__ = (
        UniqueConstraint("name", "active_key", name="uq_member_segment_name"),
        Index("ix_member_segment_status", "status"),
        {**BaseDO.__table_args__, "comment": "会员动态分群表"},
    )

    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="分群名称")
    description: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="分群描述")
    rule_expression: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, comment="规则表达式（JSON）"
    )
    user_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="分群会员人数"
    )
    last_calculate_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True, comment="最后计算时间（UTC）"
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="分群版本号")
    status: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=StatusEnum.ENABLE.code,
        comment="开启状态（1-启用，0-禁用）",
    )
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅有效记录参与业务唯一约束",
    )

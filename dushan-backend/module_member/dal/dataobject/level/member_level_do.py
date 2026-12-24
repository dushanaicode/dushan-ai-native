from sqlalchemy import Index, Integer, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.common.enums import StatusEnum
from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class MemberLevelDO(BaseDO):
    """会员等级表 DO。"""

    __tablename__ = "member_level"
    __table_args__ = (
        UniqueConstraint("level", "active_key", name="uq_member_level_num"),
        UniqueConstraint("name", "active_key", name="uq_member_level_name"),
        Index("ix_member_level_status", "status"),
        {**BaseDO.__table_args__, "comment": "会员等级表"},
    )

    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="等级名称")
    level: Mapped[int] = mapped_column(Integer, nullable=False, comment="等级序号")
    experience: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="升级所需经验"
    )
    discount_percent: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, comment="享受折扣百分比（0-100）"
    )
    icon: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="等级图标")
    background_url: Mapped[str | None] = mapped_column(
        String(255), nullable=True, comment="等级背景图"
    )
    status: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=StatusEnum.ENABLE.code,
        comment="开启状态（1-启用，0-禁用）",
    )
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅未删除记录参与唯一约束",
    )

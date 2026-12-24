from sqlalchemy import BigInteger, ForeignKeyConstraint, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class MemberLevelRecordDO(BaseDO):
    """会员等级记录表 DO。"""

    __tablename__ = "member_level_record"
    __table_args__ = (
        Index("ix_member_level_rec_user", "user_id", "create_time"),
        Index("ix_member_level_rec_level", "level_id"),
        ForeignKeyConstraint(
            ["user_id"],
            ["member_user.id"],
            name="fk_member_level_rec_user",
        ),
        {**BaseDO.__table_args__, "comment": "会员等级记录表"},
    )

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="会员用户编号")
    level_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, comment="等级编号，取消等级时为空"
    )
    level: Mapped[int] = mapped_column(Integer, nullable=False, comment="会员等级序号")
    discount_percent: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, comment="享受折扣百分比"
    )
    experience: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="本次变动或目标等级经验"
    )
    user_experience: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="变更后会员总经验"
    )
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="备注原因")
    description: Mapped[str] = mapped_column(String(255), nullable=False, comment="变更描述")

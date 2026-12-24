from sqlalchemy import (
    BigInteger,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class MemberExperienceRecordDO(BaseDO):
    """会员经验记录表 DO。"""

    __tablename__ = "member_experience_record"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "biz_type",
            "biz_id",
            "active_key",
            name="uq_member_exp_rec_biz",
        ),
        Index("ix_member_exp_rec_user", "user_id", "create_time"),
        Index("ix_member_exp_rec_biz", "biz_type", "biz_id"),
        ForeignKeyConstraint(
            ["user_id"],
            ["member_user.id"],
            name="fk_member_exp_rec_user",
        ),
        {**BaseDO.__table_args__, "comment": "会员经验记录表"},
    )

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="会员用户编号")
    biz_type: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, comment="业务类型，参见 MemberExperienceBizTypeEnum"
    )
    biz_id: Mapped[str] = mapped_column(String(64), nullable=False, comment="业务编号")
    title: Mapped[str] = mapped_column(String(128), nullable=False, comment="标题")
    description: Mapped[str] = mapped_column(String(512), nullable=False, comment="描述")
    experience: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="变动经验")
    total_experience: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="变更后的总经验"
    )
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅未删除记录参与唯一约束",
    )

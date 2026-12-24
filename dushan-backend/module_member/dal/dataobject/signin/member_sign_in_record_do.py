from datetime import date

from sqlalchemy import (
    BigInteger,
    Date,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class MemberSignInRecordDO(BaseDO):
    """会员签到记录表 DO。"""

    __tablename__ = "member_sign_in_record"
    __table_args__ = (
        UniqueConstraint("user_id", "sign_date", "active_key", name="uq_member_signin_rec_date"),
        Index("ix_member_signin_rec_user", "user_id", "create_time"),
        ForeignKeyConstraint(
            ["user_id"],
            ["member_user.id"],
            name="fk_member_signin_rec_user",
        ),
        {**BaseDO.__table_args__, "comment": "会员签到记录表"},
    )

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="会员用户编号")
    day: Mapped[int] = mapped_column(Integer, nullable=False, comment="连续第几天签到")
    point: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="签到获得积分")
    experience: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="签到获得经验"
    )
    sign_date: Mapped[date] = mapped_column(
        Date, nullable=False, comment="签到日期（按框架日期工具本地时区日历日）"
    )
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅未删除记录参与唯一约束",
    )

from sqlalchemy import BigInteger, ForeignKeyConstraint, Integer, SmallInteger, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class MemberPointAccountDO(BaseDO):
    """会员积分账户表 DO。"""

    __tablename__ = "member_point_account"
    __table_args__ = (
        UniqueConstraint("user_id", "active_key", name="uq_member_point_acct_user"),
        ForeignKeyConstraint(
            ["user_id"],
            ["member_user.id"],
            name="fk_member_point_acct_user",
        ),
        {**BaseDO.__table_args__, "comment": "会员积分账户表"},
    )

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="会员用户编号")
    balance: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="可用积分余额")
    total_earned: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="累计获得积分"
    )
    total_used: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="累计使用积分"
    )
    total_expired: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="累计过期积分"
    )
    frozen: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="当前冻结积分")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="乐观锁版本号")
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅未删除记录参与唯一约束",
    )

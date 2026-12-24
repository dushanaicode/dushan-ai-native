from sqlalchemy import Integer, SmallInteger, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.common.enums import StatusEnum
from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class MemberSignInConfigDO(BaseDO):
    """会员签到规则配置表 DO。"""

    __tablename__ = "member_sign_in_config"
    __table_args__ = (
        UniqueConstraint("day", "active_key", name="uq_member_signin_cfg_day"),
        {**BaseDO.__table_args__, "comment": "会员签到规则配置表"},
    )

    day: Mapped[int] = mapped_column(Integer, nullable=False, comment="连续签到第几天")
    point: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="奖励积分")
    experience: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="奖励经验")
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

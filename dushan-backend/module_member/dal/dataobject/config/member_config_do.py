from sqlalchemy import Boolean, Integer, SmallInteger, UniqueConstraint, false, text
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO
from module_member.definitions.enums.config.member_point_expire_type_enum import (
    MemberPointExpireTypeEnum,
)


@public_data()
class MemberConfigDO(BaseDO):
    """会员积分配置表 DO。"""

    __tablename__ = "member_config"
    __table_args__ = (
        UniqueConstraint("active_key", name="uq_member_config_active"),
        {**BaseDO.__table_args__, "comment": "会员积分配置表"},
    )

    point_trade_deduct_enable: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
        comment="积分抵扣开关",
    )
    point_trade_deduct_unit_price: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        comment="1 积分抵扣金额（单位：分）",
    )
    point_trade_deduct_max_price: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        comment="单笔积分抵扣上限（单位：分）",
    )
    point_trade_give_point: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        comment="消费 1 元赠送积分数量",
    )
    point_expire_type: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=MemberPointExpireTypeEnum.NEVER.code,
        comment="积分过期策略，参见 MemberPointExpireTypeEnum",
    )
    point_expire_value: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        comment="积分过期数值（天数或月数）",
    )
    deletion_retention_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=180, server_default=text("180"), comment="注销后保留天数"
    )
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅未删除记录参与唯一约束",
    )

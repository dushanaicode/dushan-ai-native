from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    column,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO
from module_member.definitions.enums.point.member_point_action_enum import MemberPointActionEnum
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)


@public_data()
class MemberPointRecordDO(BaseDO):
    """会员积分记录表 DO。"""

    __tablename__ = "member_point_record"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "biz_type",
            "biz_id",
            "action",
            "active_key",
            name="uq_member_point_rec_biz",
        ),
        UniqueConstraint(
            "user_id",
            "biz_type",
            "biz_id",
            "balance_op_active_key",
            name="uq_member_point_rec_balance_op",
        ),
        UniqueConstraint(
            "biz_id",
            "admin_biz_active_key",
            name="uq_member_point_rec_admin_biz",
        ),
        Index("ix_member_point_rec_user", "user_id", "create_time"),
        Index("ix_member_point_rec_expire", "expire_time", "remaining_point"),
        Index("ix_member_point_rec_frozen", "user_id", "action", "frozen_point"),
        ForeignKeyConstraint(
            ["user_id"],
            ["member_user.id"],
            name="fk_member_point_rec_user",
        ),
        {**BaseDO.__table_args__, "comment": "会员积分记录表"},
    )

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="会员用户编号")
    biz_id: Mapped[str] = mapped_column(String(64), nullable=False, comment="业务编码")
    biz_type: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, comment="业务类型，参见 MemberPointBizTypeEnum"
    )
    action: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, comment="积分动作，参见 MemberPointActionEnum"
    )
    title: Mapped[str] = mapped_column(String(128), nullable=False, comment="积分标题")
    description: Mapped[str | None] = mapped_column(String(512), nullable=True, comment="积分描述")
    point: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="变动积分")
    total_point: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="变动后的积分余额"
    )
    expire_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True, comment="过期时间（UTC），为空表示永不过期"
    )
    remaining_point: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="剩余可用积分（用于 FIFO 扣减与过期清理）"
    )
    frozen_point: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        comment="当前冻结积分（保留原批次过期时间，用于解冻核销）",
    )
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅未删除记录参与唯一约束",
    )
    balance_op_active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(
            column("action", SmallInteger).between(
                MemberPointActionEnum.ADD.code, MemberPointActionEnum.REDUCE.code
            )
        ),
        comment="仅未删除的获取与扣减记录参与同键防反向唯一约束",
    )
    admin_biz_active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(
            column("biz_type", SmallInteger) == MemberPointBizTypeEnum.ADMIN.code
        ),
        comment="仅未删除的管理员调账记录参与操作键全局唯一约束",
    )

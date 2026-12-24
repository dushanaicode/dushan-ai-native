from sqlalchemy import (
    BigInteger,
    Boolean,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    false,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class MemberAddressDO(BaseDO):
    """会员收件地址表 DO。"""

    __tablename__ = "member_address"
    __table_args__ = (
        UniqueConstraint("user_id", "default_active_key", name="uq_member_address_default"),
        Index("ix_member_address_user", "user_id", "default_status"),
        ForeignKeyConstraint(
            ["user_id"],
            ["member_user.id"],
            name="fk_member_address_user",
        ),
        {**BaseDO.__table_args__, "comment": "会员收件地址表"},
    )

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="会员用户编号")
    name: Mapped[str] = mapped_column(String(32), nullable=False, comment="收件人名称")
    mobile: Mapped[str] = mapped_column(String(32), nullable=False, comment="手机号")
    area_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="地区编号")
    detail_address: Mapped[str] = mapped_column(String(256), nullable=False, comment="收件详细地址")
    default_status: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
        comment="是否默认地址",
    )
    default_active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(default_status == true()),
        comment="仅未删除默认地址参与唯一约束",
    )

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class MemberIdentityDO(BaseDO):
    """会员身份凭证表 DO。"""

    __tablename__ = "member_identity"
    __table_args__ = (
        UniqueConstraint(
            "identity_type",
            "identifier",
            "active_key",
            name="uq_member_identity_key",
        ),
        Index("ix_member_identity_user", "user_id"),
        ForeignKeyConstraint(
            ["user_id"],
            ["member_user.id"],
            name="fk_member_identity_user",
        ),
        {**BaseDO.__table_args__, "comment": "会员身份凭证表"},
    )

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="会员用户编号")
    identity_type: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, comment="身份凭证类型，参见 MemberIdentityTypeEnum"
    )
    identifier: Mapped[str] = mapped_column(String(128), nullable=False, comment="身份唯一标识")
    verified: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
        comment="是否已验证",
    )
    verified_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True, comment="验证时间（UTC）"
    )
    extra: Mapped[dict[str, Any] | None] = mapped_column(
        JSON(none_as_null=True), nullable=True, comment="扩展信息"
    )
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅未删除记录参与唯一约束",
    )

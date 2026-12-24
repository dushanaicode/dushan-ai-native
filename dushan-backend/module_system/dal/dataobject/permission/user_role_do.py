from sqlalchemy import (
    BigInteger,
    ForeignKeyConstraint,
    SmallInteger,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class UserRoleDO(BaseDO):
    __tablename__ = "system_user_role"
    __table_args__ = (
        UniqueConstraint("user_id", "role_id", "active_key", name="uq_system_user_role_active_0"),
        ForeignKeyConstraint(["user_id"], ["system_users.id"], name="fk_system_user_role_user_id"),
        ForeignKeyConstraint(["role_id"], ["system_role.id"], name="fk_system_user_role_role_id"),
        {**BaseDO.__table_args__, **{"comment": "用户角色关联表"}},
    )

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="用户ID")
    role_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="角色ID")

    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅有效记录参与业务唯一约束",
    )

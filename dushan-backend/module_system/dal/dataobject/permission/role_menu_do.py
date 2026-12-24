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
class RoleMenuDO(BaseDO):
    __tablename__ = "system_role_menu"
    __table_args__ = (
        UniqueConstraint("role_id", "menu_id", "active_key", name="uq_system_role_menu_active_0"),
        ForeignKeyConstraint(["role_id"], ["system_role.id"], name="fk_system_role_menu_role_id"),
        {**BaseDO.__table_args__, **{"comment": "角色和菜单关联表"}},
    )

    role_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="角色ID")
    menu_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="菜单ID")

    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅有效记录参与业务唯一约束",
    )

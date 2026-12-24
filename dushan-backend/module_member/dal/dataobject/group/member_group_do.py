from sqlalchemy import Index, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.common.enums import StatusEnum
from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class MemberGroupDO(BaseDO):
    """会员分组表 DO。"""

    __tablename__ = "member_group"
    __table_args__ = (
        UniqueConstraint("name", "active_key", name="uq_member_group_name"),
        Index("ix_member_group_status", "status"),
        {**BaseDO.__table_args__, "comment": "会员分组表"},
    )

    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="分组名称")
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="备注")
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

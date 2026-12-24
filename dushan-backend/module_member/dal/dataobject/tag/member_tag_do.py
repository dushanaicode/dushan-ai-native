from sqlalchemy import SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class MemberTagDO(BaseDO):
    """会员标签表 DO。"""

    __tablename__ = "member_tag"
    __table_args__ = (
        UniqueConstraint("name", "active_key", name="uq_member_tag_name"),
        {**BaseDO.__table_args__, "comment": "会员标签表"},
    )

    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="标签名称")
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅未删除记录参与唯一约束",
    )

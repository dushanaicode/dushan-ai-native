from typing import Any

from sqlalchemy import JSON, Index, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.common.enums import StatusEnum
from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class MemberProfileIndexDO(BaseDO):
    """会员画像指标定义表 DO。"""

    __tablename__ = "member_profile_index"
    __table_args__ = (
        UniqueConstraint("code", "active_key", name="uq_member_profile_idx_code"),
        Index("ix_member_profile_idx_cat", "category", "status"),
        {**BaseDO.__table_args__, "comment": "会员画像指标定义表"},
    )

    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="指标编码")
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="指标名称")
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, comment="指标分类，参见 MemberProfileIndexCategoryEnum"
    )
    data_type: Mapped[str] = mapped_column(
        String(32), nullable=False, comment="数据类型，参见 MemberProfileIndexDataTypeEnum"
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, comment="数据来源类型")
    source_config: Mapped[dict[str, Any] | None] = mapped_column(
        JSON(none_as_null=True), nullable=True, comment="数据来源配置（JSON）"
    )
    description: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="指标描述")
    status: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=StatusEnum.ENABLE.code,
        comment="开启状态（1-启用，0-禁用）",
    )
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅有效记录参与业务唯一约束",
    )

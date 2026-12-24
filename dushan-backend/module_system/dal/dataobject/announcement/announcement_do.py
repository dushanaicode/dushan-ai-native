from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO
from module_system.definitions.enums.announcement.announcement_status_enum import (
    AnnouncementStatusEnum,
)
from module_system.definitions.enums.announcement.announcement_visible_scope_enum import (
    AnnouncementVisibleScopeEnum,
)


@public_data()
class AnnouncementDO(BaseDO):
    __tablename__ = "system_announcement"
    __table_args__ = (
        Index("ix_system_announcement_status_scope", "status", "visible_scope"),
        {**BaseDO.__table_args__, **{"comment": "公告表"}},
    )

    title: Mapped[str] = mapped_column(String(100), nullable=False, comment="公告标题")
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="公告内容")
    status: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=AnnouncementStatusEnum.DRAFT.code,
        comment="公告状态（0-草稿，1-待发布，2-已发布，3-已过期）",
    )
    is_top: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, comment="是否置顶")
    sort: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="排序序号（数值越小越靠前）"
    )
    category: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, comment="公告类别，参见 AnnouncementCategoryEnum"
    )
    visible_scope: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=AnnouncementVisibleScopeEnum.ADMIN.code,
        comment="可见范围（0-全部，1-仅会员，2-仅管理员）",
    )
    publish_time: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="发布时间"
    )
    expire_time: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="过期时间"
    )
    publisher: Mapped[str] = mapped_column(String(64), nullable=False, comment="发布人")

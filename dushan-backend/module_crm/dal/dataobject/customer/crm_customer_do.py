from datetime import date, datetime

from sqlalchemy import (
    Date,
    DateTime,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class CrmCustomerDO(BaseDO):
    """客户档案。"""

    __tablename__ = "crm_customer"
    __table_args__ = (
        Index("ix_crm_customer_stage", "stage", "id"),
        Index("ix_crm_customer_follow", "next_follow_date", "id"),
        {**BaseDO.__table_args__, "comment": "客户档案"},
    )

    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="个人或公司名称")
    source: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="来源")
    stage: Mapped[str] = mapped_column(String(12), nullable=False, comment="阶段（LEAD、CUSTOMER）")
    converted_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="首次转客时间（UTC）"
    )
    next_follow_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="当前回访日")
    version: Mapped[int] = mapped_column(Integer, nullable=False, comment="档案版本")

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class CrmReceivableDO(BaseDO):
    """应收款。"""

    __tablename__ = "crm_receivable"
    __table_args__ = (
        ForeignKeyConstraint(
            ["customer_id"], ["crm_customer.id"], name="fk_crm_receivable_customer"
        ),
        UniqueConstraint("entry_no", name="uq_crm_receivable_entry"),
        Index("ix_crm_receivable_state", "state", "due_date", "id"),
        Index("ix_crm_receivable_customer", "customer_id", "id"),
        {**BaseDO.__table_args__, "comment": "应收款"},
    )

    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="档案编号")
    entry_no: Mapped[str] = mapped_column(String(36), nullable=False, comment="唯一登记单号")
    title: Mapped[str] = mapped_column(String(128), nullable=False, comment="收款事项")
    amount_fen: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="人民币金额（分）")
    due_date: Mapped[date] = mapped_column(Date, nullable=False, comment="应收日")
    state: Mapped[str] = mapped_column(
        String(12), nullable=False, comment="状态（OPEN、RECEIVED、VOID）"
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="标收或作废时间（UTC）"
    )

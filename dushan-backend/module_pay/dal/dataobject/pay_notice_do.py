from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class PayNoticeDO(BaseDO):
    __tablename__ = "pay_notice"
    __table_args__ = (
        ForeignKeyConstraint(["order_id"], ["pay_order.id"], name="fk_pay_notice_order"),
        ForeignKeyConstraint(["refund_id"], ["pay_refund.id"], name="fk_pay_notice_refund"),
        UniqueConstraint("event_no", name="uq_pay_notice_event_no"),
        UniqueConstraint("order_id", "event_type", name="uq_pay_notice_event_type"),
        Index("ix_pay_notice_next_at", "state", "next_at", "id"),
        {**BaseDO.__table_args__, "comment": "业务通知"},
    )

    event_no: Mapped[str] = mapped_column(String(32), comment="事件号")
    order_id: Mapped[int] = mapped_column(BigInteger, comment="主单ID")
    refund_id: Mapped[int | None] = mapped_column(BigInteger, comment="退款ID")
    event_type: Mapped[str] = mapped_column(String(16), comment="事件类型")
    state: Mapped[str] = mapped_column(String(16), comment="状态")
    attempts: Mapped[int] = mapped_column(Integer, default=0, comment="执行次数")
    next_at: Mapped[datetime | None] = mapped_column(DateTime, comment="下次执行时间")
    lease_token: Mapped[str | None] = mapped_column(String(32), comment="租约令牌")
    lease_until: Mapped[datetime | None] = mapped_column(DateTime, comment="租约到期时间")
    last_code: Mapped[str | None] = mapped_column(String(32), comment="处理码")
    done_at: Mapped[datetime | None] = mapped_column(DateTime, comment="完成时间")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")

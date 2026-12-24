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
class PayNoticeLogDO(BaseDO):
    __tablename__ = "pay_notice_log"
    __table_args__ = (
        ForeignKeyConstraint(["notice_id"], ["pay_notice.id"], name="fk_pay_notice_log_notice"),
        UniqueConstraint("notice_id", "attempt_no", name="uq_pay_notice_log_notice_id"),
        Index("ix_pay_notice_log_started_at", "started_at", "id"),
        {**BaseDO.__table_args__, "comment": "通知执行日志"},
    )

    notice_id: Mapped[int] = mapped_column(BigInteger, comment="通知ID")
    attempt_no: Mapped[int] = mapped_column(Integer, comment="执行序号")
    started_at: Mapped[datetime] = mapped_column(DateTime, comment="开始时间")
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, comment="结束时间")
    outcome: Mapped[str | None] = mapped_column(String(16), comment="事务结论")
    result_code: Mapped[str | None] = mapped_column(String(32), comment="处理结果码")

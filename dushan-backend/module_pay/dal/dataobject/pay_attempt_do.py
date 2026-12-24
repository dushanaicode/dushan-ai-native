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
class PayAttemptDO(BaseDO):
    __tablename__ = "pay_attempt"
    __table_args__ = (
        ForeignKeyConstraint(["order_id"], ["pay_order.id"], name="fk_pay_attempt_order"),
        ForeignKeyConstraint(["channel_id"], ["pay_channel.id"], name="fk_pay_attempt_channel"),
        UniqueConstraint("order_id", "seq_no", name="uq_pay_attempt_seq_no"),
        UniqueConstraint("order_id", "request_key", name="uq_pay_attempt_request_key"),
        UniqueConstraint("out_trade_no", name="uq_pay_attempt_out_trade_no"),
        Index("ix_pay_attempt_next_check_at", "state", "next_check_at", "id"),
        Index("ix_pay_attempt_channel_id", "channel_id", "id"),
        {**BaseDO.__table_args__, "comment": "支付尝试"},
    )

    order_id: Mapped[int] = mapped_column(BigInteger, comment="主单ID")
    seq_no: Mapped[int] = mapped_column(Integer, comment="尝试序号")
    channel_id: Mapped[int] = mapped_column(BigInteger, comment="渠道ID")
    request_key: Mapped[str] = mapped_column(String(64), comment="请求键")
    out_trade_no: Mapped[str] = mapped_column(String(32), comment="商户外单号")
    state: Mapped[str] = mapped_column(String(16), comment="状态")
    expires_at: Mapped[datetime] = mapped_column(DateTime, comment="截止时间")
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime, comment="下次查询时间")
    check_count: Mapped[int] = mapped_column(Integer, default=0, comment="查询次数")
    lease_token: Mapped[str | None] = mapped_column(String(32), comment="租约令牌")
    lease_until: Mapped[datetime | None] = mapped_column(DateTime, comment="租约到期时间")
    last_code: Mapped[str | None] = mapped_column(String(32), comment="处理码")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")

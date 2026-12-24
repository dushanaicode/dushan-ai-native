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
class PayRefundDO(BaseDO):
    __tablename__ = "pay_refund"
    __table_args__ = (
        ForeignKeyConstraint(["app_id"], ["pay_app.id"], name="fk_pay_refund_app"),
        ForeignKeyConstraint(["receipt_id"], ["pay_receipt.id"], name="fk_pay_refund_receipt"),
        UniqueConstraint("app_id", "biz_refund_no", name="uq_pay_refund_biz_refund_no"),
        UniqueConstraint("out_refund_no", name="uq_pay_refund_out_refund_no"),
        UniqueConstraint("receipt_id", name="uq_pay_refund_receipt_id"),
        Index("ix_pay_refund_next_check_at", "state", "next_check_at", "id"),
        {**BaseDO.__table_args__, "comment": "全额原路退款"},
    )

    app_id: Mapped[int] = mapped_column(BigInteger, comment="应用ID")
    receipt_id: Mapped[int] = mapped_column(BigInteger, comment="流水ID")
    biz_refund_no: Mapped[str] = mapped_column(String(64), comment="业务退款号")
    out_refund_no: Mapped[str] = mapped_column(String(32), comment="商户退款号")
    amount_fen: Mapped[int] = mapped_column(BigInteger, comment="金额（分）")
    reason_code: Mapped[str] = mapped_column(String(32), comment="原因码")
    state: Mapped[str] = mapped_column(String(16), comment="状态")
    channel_refund_no: Mapped[str | None] = mapped_column(String(64), comment="渠道退款号")
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime, comment="退款时间")
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime, comment="下次查询时间")
    check_count: Mapped[int] = mapped_column(Integer, default=0, comment="查询次数")
    lease_token: Mapped[str | None] = mapped_column(String(32), comment="租约令牌")
    lease_until: Mapped[datetime | None] = mapped_column(DateTime, comment="租约到期时间")
    last_code: Mapped[str | None] = mapped_column(String(32), comment="处理码")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")

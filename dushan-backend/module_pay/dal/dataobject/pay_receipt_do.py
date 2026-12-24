from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class PayReceiptDO(BaseDO):
    __tablename__ = "pay_receipt"
    __table_args__ = (
        ForeignKeyConstraint(["attempt_id"], ["pay_attempt.id"], name="fk_pay_receipt_attempt"),
        UniqueConstraint("provider", "merchant_no", "trade_no", name="uq_pay_receipt_provider"),
        Index("ix_pay_receipt_attempt_id", "attempt_id", "id"),
        Index("ix_pay_receipt_disposition", "disposition", "id"),
        {**BaseDO.__table_args__, "comment": "收款流水"},
    )

    attempt_id: Mapped[int] = mapped_column(BigInteger, comment="尝试ID")
    provider: Mapped[str] = mapped_column(String(12), comment="支付机构")
    merchant_no: Mapped[str] = mapped_column(String(64), comment="商户号")
    trade_no: Mapped[str] = mapped_column(String(64), comment="渠道交易号")
    amount_fen: Mapped[int] = mapped_column(BigInteger, comment="金额（分）")
    currency: Mapped[str] = mapped_column(String(3), comment="币种")
    paid_at: Mapped[datetime] = mapped_column(DateTime, comment="收款时间")
    disposition: Mapped[str] = mapped_column(String(12), comment="入账处置")
    reason_code: Mapped[str | None] = mapped_column(String(32), comment="原因码")

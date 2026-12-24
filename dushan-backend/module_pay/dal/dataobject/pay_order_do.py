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
class PayOrderDO(BaseDO):
    __tablename__ = "pay_order"
    __table_args__ = (
        ForeignKeyConstraint(["app_id"], ["pay_app.id"], name="fk_pay_order_app"),
        UniqueConstraint("app_id", "biz_no", name="uq_pay_order_biz_no"),
        Index("ix_pay_order_member_id", "member_id", "state", "create_time", "id"),
        Index("ix_pay_order_expires_at", "state", "expires_at", "id"),
        Index("ix_pay_order_app_id", "app_id", "state", "id"),
        {**BaseDO.__table_args__, "comment": "支付主单"},
    )

    app_id: Mapped[int] = mapped_column(BigInteger, comment="应用ID")
    biz_no: Mapped[str] = mapped_column(String(64), comment="业务单号")
    member_id: Mapped[int] = mapped_column(BigInteger, comment="会员ID")
    subject: Mapped[str] = mapped_column(String(127), comment="订单标题")
    amount_fen: Mapped[int] = mapped_column(BigInteger, comment="金额（分）")
    currency: Mapped[str] = mapped_column(String(3), comment="币种")
    state: Mapped[str] = mapped_column(String(16), comment="状态")
    expires_at: Mapped[datetime] = mapped_column(DateTime, comment="截止时间")
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, comment="尝试次数")
    paid_seq: Mapped[int | None] = mapped_column(Integer, comment="首次成功序号")
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, comment="收款时间")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, comment="关闭时间")
    review_code: Mapped[str | None] = mapped_column(String(32), comment="复核码")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")

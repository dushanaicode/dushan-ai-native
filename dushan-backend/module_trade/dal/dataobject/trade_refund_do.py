from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    column,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class TradeRefundDO(BaseDO):
    __tablename__ = "trade_refund"
    __table_args__ = (
        ForeignKeyConstraint(["order_id"], ["trade_order.id"], name="fk_tr_r_order"),
        UniqueConstraint("biz_refund_no", name="uq_tr_r_no"),
        UniqueConstraint("order_id", "live_key", name="uq_tr_r_live"),
        UniqueConstraint("pay_refund_id", "pay_key", name="uq_tr_r_pay"),
        Index("ix_tr_r_state", "state", "create_time", "id"),
        Index("ix_tr_r_order", "order_id", "id"),
        CheckConstraint("amount_fen BETWEEN 1 AND 9999999999", name="ck_tr_r_amount"),
        CheckConstraint("version > 0 AND length(trim(request_reason)) > 0", name="ck_tr_r_request"),
        CheckConstraint(
            "state IN ('REQUESTED','REJECTED','APPROVED','SUCCESS')", name="ck_tr_r_state"
        ),
        CheckConstraint(
            "(state = 'REQUESTED' AND reviewer_id IS NULL AND reviewed_at IS NULL AND review_note IS NULL)"
            " OR (state <> 'REQUESTED' AND reviewer_id IS NOT NULL AND reviewer_id > 0 AND reviewed_at IS NOT NULL"
            " AND (state <> 'REJECTED' OR (review_note IS NOT NULL AND length(trim(review_note)) > 0)))",
            name="ck_tr_r_review",
        ),
        CheckConstraint(
            "(state IN ('APPROVED','SUCCESS') AND approved_pay_version IS NOT NULL AND approved_pay_version > 0"
            " AND reason_code IS NOT NULL AND reason_code IN ('CUSTOMER_REQUEST','ORDER_ERROR'))"
            " OR (state NOT IN ('APPROVED','SUCCESS') AND approved_pay_version IS NULL AND reason_code IS NULL AND evidence_ref IS NULL)",
            name="ck_tr_r_approval",
        ),
        CheckConstraint(
            "(state = 'SUCCESS' AND pay_refund_id IS NOT NULL AND pay_refund_id > 0 AND refunded_at IS NOT NULL)"
            " OR (state <> 'SUCCESS' AND pay_refund_id IS NULL AND refunded_at IS NULL)",
            name="ck_tr_r_success",
        ),
        {**BaseDO.__table_args__, "comment": "整单退款申请"},
    )

    order_id: Mapped[int] = mapped_column(BigInteger, comment="交易订单编号")
    biz_refund_no: Mapped[str] = mapped_column(String(32), comment="业务退款号及申请键")
    amount_fen: Mapped[int] = mapped_column(BigInteger, comment="原实收全额（分）")
    request_reason: Mapped[str] = mapped_column(String(256), comment="申请原因")
    state: Mapped[str] = mapped_column(String(16), comment="售后状态")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="申请版本")
    reviewer_id: Mapped[int | None] = mapped_column(BigInteger, comment="审核人编号")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, comment="审核时间")
    review_note: Mapped[str | None] = mapped_column(String(256), comment="审核说明")
    evidence_ref: Mapped[str | None] = mapped_column(String(64), comment="退回验收或撤权凭据号")
    reason_code: Mapped[str | None] = mapped_column(String(32), comment="退款原因码")
    approved_pay_version: Mapped[int | None] = mapped_column(Integer, comment="批准时支付主单版本")
    pay_refund_id: Mapped[int | None] = mapped_column(
        BigInteger, comment="退款到账时登记的支付退款编号"
    )
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime, comment="退款成功时间")
    live_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(column("state").in_(("REQUESTED", "APPROVED", "SUCCESS"))),
        comment="活动或成功申请标记",
    )
    pay_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(column("pay_refund_id").is_not(None)),
        comment="支付退款标记",
    )

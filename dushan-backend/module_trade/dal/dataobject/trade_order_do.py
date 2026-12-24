from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class TradeOrderDO(BaseDO):
    __tablename__ = "trade_order"
    __table_args__ = (
        UniqueConstraint("order_no", name="uq_tr_o_no"),
        UniqueConstraint("pay_order_id", name="uq_tr_o_pay"),
        Index("ix_tr_o_member", "member_id", "create_time", "id"),
        Index("ix_tr_o_state", "state", "create_time", "id"),
        Index("ix_tr_o_due", "state", "next_check_at", "id"),
        CheckConstraint(
            "member_id > 0 AND pay_order_id > 0 AND spu_id > 0 AND sku_id > 0", name="ck_tr_o_ids"
        ),
        CheckConstraint("version > 0 AND spu_version > 0", name="ck_tr_o_version"),
        CheckConstraint("quantity BETWEEN 1 AND 99", name="ck_tr_o_qty"),
        CheckConstraint(
            "unit_price_fen BETWEEN 1 AND 9999999999 AND amount_fen BETWEEN 1 AND 9999999999"
            " AND amount_fen = quantity * unit_price_fen AND currency = 'CNY'",
            name="ck_tr_o_amount",
        ),
        CheckConstraint(
            "state IN ('WAIT_PAY','TO_FULFILL','FULFILLING','SHIPPED','COMPLETED','CANCELLED','REFUNDED')",
            name="ck_tr_o_state",
        ),
        CheckConstraint(
            "state NOT IN ('WAIT_PAY','SHIPPED') OR next_check_at IS NOT NULL",
            name="ck_tr_o_due",
        ),
        CheckConstraint(
            "(fulfillment_type = 'MANUAL' AND quantity = 1 AND state <> 'SHIPPED'"
            " AND delivery_target IS NOT NULL AND length(trim(delivery_target)) > 0"
            " AND receiver_name IS NULL AND receiver_mobile IS NULL AND receiver_address IS NULL)"
            " OR (fulfillment_type = 'EXPRESS' AND delivery_target IS NULL"
            " AND receiver_name IS NOT NULL AND length(trim(receiver_name)) > 0"
            " AND receiver_mobile IS NOT NULL AND length(trim(receiver_mobile)) > 0"
            " AND receiver_address IS NOT NULL AND length(trim(receiver_address)) > 0)",
            name="ck_tr_o_delivery",
        ),
        CheckConstraint(
            "(state = 'WAIT_PAY' AND paid_at IS NULL AND cancelled_at IS NULL)"
            " OR (state = 'CANCELLED' AND cancelled_at IS NOT NULL AND paid_at IS NULL)"
            " OR (state NOT IN ('WAIT_PAY','CANCELLED') AND paid_at IS NOT NULL AND cancelled_at IS NULL)",
            name="ck_tr_o_payment",
        ),
        CheckConstraint(
            "(claimed_by IS NULL AND claimed_at IS NULL AND state NOT IN ('FULFILLING','SHIPPED','COMPLETED'))"
            " OR (claimed_by IS NOT NULL AND claimed_by > 0 AND claimed_at IS NOT NULL"
            " AND (state IN ('FULFILLING','SHIPPED','COMPLETED')"
            " OR (state = 'REFUNDED' AND (shipped_at IS NOT NULL OR completed_at IS NOT NULL))))",
            name="ck_tr_o_claim",
        ),
        CheckConstraint(
            "(carrier IS NULL AND tracking_no IS NULL AND shipped_at IS NULL AND auto_receive_at IS NULL"
            " AND state <> 'SHIPPED' AND (state <> 'COMPLETED' OR fulfillment_type = 'MANUAL'))"
            " OR (fulfillment_type = 'EXPRESS' AND state IN ('SHIPPED','COMPLETED','REFUNDED')"
            " AND carrier IS NOT NULL AND length(trim(carrier)) > 0"
            " AND tracking_no IS NOT NULL AND length(trim(tracking_no)) > 0 AND shipped_at IS NOT NULL"
            " AND auto_receive_at IS NOT NULL AND claimed_by IS NOT NULL)",
            name="ck_tr_o_ship",
        ),
        CheckConstraint(
            "(delivery_ref IS NULL AND delivery_note IS NULL AND (fulfillment_type = 'EXPRESS' OR completed_at IS NULL))"
            " OR (fulfillment_type = 'MANUAL' AND delivery_ref IS NOT NULL AND length(trim(delivery_ref)) > 0"
            " AND delivery_note IS NOT NULL AND length(trim(delivery_note)) > 0"
            " AND completed_at IS NOT NULL AND claimed_by IS NOT NULL)",
            name="ck_tr_o_manual",
        ),
        CheckConstraint(
            "(completed_at IS NULL AND state <> 'COMPLETED') OR (completed_at IS NOT NULL"
            " AND state IN ('COMPLETED','REFUNDED') AND (fulfillment_type = 'MANUAL' OR shipped_at IS NOT NULL))",
            name="ck_tr_o_complete",
        ),
        {**BaseDO.__table_args__, "comment": "交易订单"},
    )

    order_no: Mapped[str] = mapped_column(String(32), comment="交易单号及购买请求键")
    member_id: Mapped[int] = mapped_column(BigInteger, comment="会员编号")
    pay_order_id: Mapped[int] = mapped_column(BigInteger, comment="支付主单编号")
    spu_id: Mapped[int] = mapped_column(BigInteger, comment="商品编号")
    sku_id: Mapped[int] = mapped_column(BigInteger, comment="规格组合编号")
    spu_version: Mapped[int] = mapped_column(Integer, comment="确认时商品版本")
    product_name: Mapped[str] = mapped_column(String(128), comment="成交商品名称")
    spec_key: Mapped[str] = mapped_column(String(120), comment="规格组合键")
    spec_text: Mapped[str | None] = mapped_column(String(512), comment="成交规格说明")
    fulfillment_type: Mapped[str] = mapped_column(String(16), comment="交付方式")
    quantity: Mapped[int] = mapped_column(Integer, comment="成交数量")
    unit_price_fen: Mapped[int] = mapped_column(BigInteger, comment="成交单价（分）")
    amount_fen: Mapped[int] = mapped_column(BigInteger, comment="订单总额（分）")
    currency: Mapped[str] = mapped_column(String(3), comment="币种")
    state: Mapped[str] = mapped_column(String(16), comment="订单状态")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="订单版本")
    expires_at: Mapped[datetime] = mapped_column(DateTime, comment="支付截止时间")
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime, comment="下一次核对时间")
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, comment="付款时间")
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, comment="取消时间")
    delivery_target: Mapped[str | None] = mapped_column(String(128), comment="开通对象")
    receiver_name: Mapped[str | None] = mapped_column(String(32), comment="收件人")
    receiver_mobile: Mapped[str | None] = mapped_column(String(32), comment="收件电话")
    receiver_address: Mapped[str | None] = mapped_column(String(512), comment="收件地址")
    claimed_by: Mapped[int | None] = mapped_column(BigInteger, comment="领取人编号")
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime, comment="领取时间")
    carrier: Mapped[str | None] = mapped_column(String(64), comment="承运方")
    tracking_no: Mapped[str | None] = mapped_column(String(64), comment="运单号")
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime, comment="发货时间")
    auto_receive_at: Mapped[datetime | None] = mapped_column(DateTime, comment="自动确认期限")
    delivery_ref: Mapped[str | None] = mapped_column(String(64), comment="开通凭据号")
    delivery_note: Mapped[str | None] = mapped_column(String(256), comment="开通说明")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, comment="完成时间")

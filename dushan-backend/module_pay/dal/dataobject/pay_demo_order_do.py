from sqlalchemy import (
    BigInteger,
    Boolean,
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
class PayDemoOrderDO(BaseDO):
    __tablename__ = "pay_demo_order"
    __table_args__ = (
        ForeignKeyConstraint(
            ["pay_order_id"], ["pay_order.id"], name="fk_pay_demo_order_pay_order"
        ),
        UniqueConstraint("pay_order_id", name="uq_pay_demo_order_pay_order_id"),
        Index("ix_pay_demo_order_member_id", "member_id", "create_time", "id"),
        {**BaseDO.__table_args__, "comment": "示例订单"},
    )

    member_id: Mapped[int] = mapped_column(BigInteger, comment="会员ID")
    title: Mapped[str] = mapped_column(String(127), comment="标题")
    amount_fen: Mapped[int] = mapped_column(BigInteger, comment="金额（分）")
    pay_order_id: Mapped[int] = mapped_column(BigInteger, comment="支付主单ID")
    paid: Mapped[bool] = mapped_column(Boolean, default=False, comment="已付")
    refunded: Mapped[bool] = mapped_column(Boolean, default=False, comment="已退")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")

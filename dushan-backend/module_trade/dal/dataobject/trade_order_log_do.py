from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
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
class TradeOrderLogDO(BaseDO):
    __tablename__ = "trade_order_log"
    __table_args__ = (
        ForeignKeyConstraint(["order_id"], ["trade_order.id"], name="fk_tr_l_order"),
        UniqueConstraint("order_id", "order_version", name="uq_tr_l_ver"),
        UniqueConstraint("event_no", "event_key", name="uq_tr_l_event"),
        CheckConstraint(
            "(action = 'CREATE' AND order_version = 1 AND from_state IS NULL AND to_state = 'WAIT_PAY')"
            " OR (action <> 'CREATE' AND order_version > 1 AND from_state IS NOT NULL"
            " AND from_state IN ('WAIT_PAY','TO_FULFILL','FULFILLING','SHIPPED','COMPLETED'))",
            name="ck_tr_l_version",
        ),
        CheckConstraint(
            "to_state IN ('WAIT_PAY','TO_FULFILL','FULFILLING','SHIPPED','COMPLETED','CANCELLED','REFUNDED')",
            name="ck_tr_l_state",
        ),
        CheckConstraint(
            "(actor_type IN ('MEMBER','ADMIN') AND actor_id IS NOT NULL AND actor_id > 0)"
            " OR (actor_type IN ('JOB','PAY_NOTICE') AND actor_id IS NULL)",
            name="ck_tr_l_actor",
        ),
        CheckConstraint(
            "(actor_type = 'PAY_NOTICE' AND action IN ('PAID','REFUNDED') AND event_no IS NOT NULL)"
            " OR (actor_type <> 'PAY_NOTICE' AND action NOT IN ('PAID','REFUNDED') AND event_no IS NULL)",
            name="ck_tr_l_notice",
        ),
        CheckConstraint(
            "(action IN ('APPLY','REJECT','APPROVE','REFUNDED') AND refund_id IS NOT NULL AND refund_id > 0)"
            " OR (action IN ('CREATE','CANCEL','PAID','CLAIM','RELEASE','SHIP','COMPLETE','RECEIVE','AUTO_RECEIVE') AND refund_id IS NULL)",
            name="ck_tr_l_refund",
        ),
        {**BaseDO.__table_args__, "comment": "交易订单时间线"},
    )

    order_id: Mapped[int] = mapped_column(BigInteger, comment="交易订单编号")
    order_version: Mapped[int] = mapped_column(Integer, comment="变更后订单版本")
    action: Mapped[str] = mapped_column(String(32), comment="交易动作")
    from_state: Mapped[str | None] = mapped_column(String(16), comment="原订单状态")
    to_state: Mapped[str] = mapped_column(String(16), comment="新订单状态")
    actor_type: Mapped[str] = mapped_column(String(16), comment="触发方")
    actor_id: Mapped[int | None] = mapped_column(BigInteger, comment="实际经办人编号")
    refund_id: Mapped[int | None] = mapped_column(BigInteger, comment="交易申请编号")
    event_no: Mapped[str | None] = mapped_column(String(32), comment="支付事件号")
    occurred_at: Mapped[datetime] = mapped_column(DateTime, comment="发生时间")
    reason: Mapped[str | None] = mapped_column(String(256), comment="办理原因或审批凭据号")
    event_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(column("event_no").is_not(None)),
        comment="支付事件标记",
    )

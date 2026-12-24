from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class ImReceptionDO(BaseDO):
    __tablename__ = "im_reception"
    __table_args__ = (
        ForeignKeyConstraint(["conversation_id"], ["im_conversation.id"], name="fk_im_rec_conv"),
        Index("ix_im_rec_round", "conversation_id", "round_no"),
        {**BaseDO.__table_args__, "comment": "客服接待段"},
    )

    conversation_id: Mapped[int] = mapped_column(BigInteger, comment="会话 ID")
    round_no: Mapped[int] = mapped_column(Integer, comment="进线轮次")
    receiver_type: Mapped[str] = mapped_column(String(5), comment="接待者类型 human / ai")
    agent_id: Mapped[int] = mapped_column(BigInteger, comment="客服 ID")
    start_kind: Mapped[str] = mapped_column(String(16), comment="接手方式")
    started_at: Mapped[datetime] = mapped_column(DateTime, comment="开始时间（UTC）")
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, comment="结束时间（UTC）")
    end_reason: Mapped[str | None] = mapped_column(String(32), comment="结束原因")

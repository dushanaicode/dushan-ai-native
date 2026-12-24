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
class ImServiceSessionDO(BaseDO):
    __tablename__ = "im_service_session"
    __table_args__ = (
        ForeignKeyConstraint(["conversation_id"], ["im_conversation.id"], name="fk_im_ss_conv"),
        UniqueConstraint("conversation_id", name="uq_im_ss_conv"),
        UniqueConstraint("member_id", name="uq_im_ss_member"),
        UniqueConstraint("queue_no", name="uq_im_ss_queue"),
        Index("ix_im_ss_queue", "state", "queue_no"),
        Index("ix_im_ss_active", "current_agent_id", "state"),
        {**BaseDO.__table_args__, "comment": "会员客服当前状态"},
    )

    conversation_id: Mapped[int] = mapped_column(BigInteger, comment="会话 ID")
    member_id: Mapped[int] = mapped_column(BigInteger, comment="会员 ID")
    round_no: Mapped[int] = mapped_column(Integer, comment="进线轮次")
    state: Mapped[str] = mapped_column(String(7), comment="waiting / serving / ended")
    version: Mapped[int] = mapped_column(Integer, comment="接待版本")
    queue_no: Mapped[int] = mapped_column(BigInteger, comment="本轮队号")
    queued_at: Mapped[datetime] = mapped_column(DateTime, comment="本轮进线时间（UTC）")
    current_agent_id: Mapped[int | None] = mapped_column(BigInteger, comment="当前客服 ID")
    current_reception_id: Mapped[int | None] = mapped_column(BigInteger, comment="当前接待段 ID")
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, comment="结束时间（UTC）")

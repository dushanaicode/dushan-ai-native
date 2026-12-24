from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class ImServiceEventDO(BaseDO):
    __tablename__ = "im_service_event"
    __table_args__ = (
        ForeignKeyConstraint(["conversation_id"], ["im_conversation.id"], name="fk_im_evt_conv"),
        UniqueConstraint("conversation_id", "seq", name="uq_im_evt_seq"),
        UniqueConstraint("conversation_id", "version", name="uq_im_evt_version"),
        UniqueConstraint("operation_key", name="uq_im_evt_key"),
        {**BaseDO.__table_args__, "comment": "客服操作记录和历史分割线"},
    )

    conversation_id: Mapped[int] = mapped_column(BigInteger, comment="会话 ID")
    seq: Mapped[int] = mapped_column(BigInteger, comment="会话内序号")
    version: Mapped[int] = mapped_column(Integer, comment="提交版本")
    expected_version: Mapped[int] = mapped_column(Integer, comment="请求时版本")
    round_no: Mapped[int] = mapped_column(Integer, comment="进线轮次")
    event_type: Mapped[str] = mapped_column(String(16), comment="动作")
    operation_key: Mapped[str] = mapped_column(String(96), comment="操作唯一键")
    actor_type: Mapped[str] = mapped_column(String(6), comment="操作主体 member / admin / system")
    actor_id: Mapped[int | None] = mapped_column(BigInteger, comment="操作人 ID，系统操作为空")
    from_reception_id: Mapped[int | None] = mapped_column(BigInteger, comment="原接待段 ID")
    to_reception_id: Mapped[int | None] = mapped_column(BigInteger, comment="新接待段 ID")
    from_agent_id: Mapped[int | None] = mapped_column(BigInteger, comment="来源客服 ID")
    to_agent_id: Mapped[int | None] = mapped_column(BigInteger, comment="目标客服 ID")
    from_name: Mapped[str | None] = mapped_column(String(30), comment="来源称谓快照")
    to_name: Mapped[str | None] = mapped_column(String(30), comment="目标称谓快照")
    reason: Mapped[str | None] = mapped_column(String(32), comment="内部原因")
    event_time: Mapped[datetime] = mapped_column(DateTime, comment="事件时间（UTC）")

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import data_permission
from framework.starter_database.public import BaseDO


@data_permission(
    permission_type="user_scope", user_id_column="user_id", description="对话消息员工范围"
)
class AiMessageDO(BaseDO):
    __tablename__ = "ai_message"
    __table_args__ = (
        ForeignKeyConstraint(
            ["conversation_id"], ["ai_conversation.id"], name="fk_ai_message_conversation"
        ),
        CheckConstraint("role IN ('user', 'assistant')", name="ck_ai_message_role"),
        CheckConstraint(
            "state IN ('running', 'waiting', 'completed', 'failed', 'cancelled', 'unknown')",
            name="ck_ai_message_state",
        ),
        UniqueConstraint(
            "conversation_id", "request_id", "role", name="uq_ai_message_conversation_id"
        ),
        Index("ix_ai_message_user_id", "user_id", "conversation_id", "id"),
        {**BaseDO.__table_args__, "comment": "对话消息"},
    )

    conversation_id: Mapped[int] = mapped_column(BigInteger, comment="对话编号")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="员工编号")
    request_id: Mapped[str] = mapped_column(String(32), comment="轮次标识")
    request_hash: Mapped[str] = mapped_column(String(64), comment="请求摘要")
    role: Mapped[str] = mapped_column(
        String(12).with_variant(String(12, collation="utf8mb4_bin"), "mysql"), comment="角色"
    )
    text: Mapped[str | None] = mapped_column(
        Text().with_variant(LONGTEXT(), "mysql"), comment="消息正文"
    )
    state: Mapped[str] = mapped_column(
        String(16).with_variant(String(16, collation="utf8mb4_bin"), "mysql"), comment="轮次状态"
    )
    deadline_at: Mapped[datetime] = mapped_column(DateTime, comment="轮次截止时间（UTC）")
    auth_revision: Mapped[str] = mapped_column(String(256), comment="授权版本摘要")
    error_code: Mapped[int | None] = mapped_column(Integer, comment="错误码")

from sqlalchemy import BigInteger, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import data_permission
from framework.starter_database.public import BaseDO


@data_permission(
    permission_type="user_scope", user_id_column="user_id", description="本人对话员工范围"
)
class AiConversationDO(BaseDO):
    __tablename__ = "ai_conversation"
    __table_args__ = (
        ForeignKeyConstraint(["model_id"], ["ai_model.id"], name="fk_ai_conversation_model"),
        UniqueConstraint("user_id", "request_id", name="uq_ai_conversation_user_id"),
        Index("ix_ai_conversation_user_id", "user_id", "update_time", "id"),
        {**BaseDO.__table_args__, "comment": "本人对话"},
    )

    user_id: Mapped[int] = mapped_column(BigInteger, comment="员工编号")
    model_id: Mapped[int] = mapped_column(BigInteger, comment="模型编号")
    request_id: Mapped[str] = mapped_column(String(32), comment="创建请求标识")
    current_request_id: Mapped[str | None] = mapped_column(String(32), comment="最新轮次标识")

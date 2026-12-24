from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import data_permission
from framework.starter_database.public import BaseDO


@data_permission(
    permission_type="user_scope", user_id_column="user_id", description="模型调用用量员工范围"
)
class AiUsageDO(BaseDO):
    __tablename__ = "ai_usage"
    __table_args__ = (
        ForeignKeyConstraint(
            ["conversation_id"], ["ai_conversation.id"], name="fk_ai_usage_conversation"
        ),
        CheckConstraint("step BETWEEN 1 AND 12", name="ck_ai_usage_step"),
        ForeignKeyConstraint(["provider_id"], ["ai_provider.id"], name="fk_ai_usage_provider"),
        ForeignKeyConstraint(["model_id"], ["ai_model.id"], name="fk_ai_usage_model"),
        CheckConstraint(
            "state IN ('started', 'completed', 'failed', 'cancelled', 'unknown')",
            name="ck_ai_usage_state",
        ),
        CheckConstraint("meter IN ('actual', 'estimated', 'unknown')", name="ck_ai_usage_meter"),
        CheckConstraint("input_tokens >= 0", name="ck_ai_usage_input_tokens"),
        CheckConstraint("output_tokens >= 0", name="ck_ai_usage_output_tokens"),
        CheckConstraint("elapsed_ms >= 0", name="ck_ai_usage_elapsed_ms"),
        CheckConstraint(
            "(meter = 'unknown' AND input_tokens IS NULL AND output_tokens IS NULL) OR (meter <> 'unknown' AND input_tokens IS NOT NULL AND output_tokens IS NOT NULL)",
            name="ck_ai_usage_counts",
        ),
        UniqueConstraint(
            "conversation_id", "request_id", "step", name="uq_ai_usage_conversation_id"
        ),
        Index("ix_ai_usage_user_id", "user_id", "create_time", "id"),
        Index("ix_ai_usage_model_id", "model_id", "create_time"),
        {**BaseDO.__table_args__, "comment": "模型调用用量"},
    )

    conversation_id: Mapped[int] = mapped_column(BigInteger, comment="对话编号")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="员工编号")
    request_id: Mapped[str] = mapped_column(String(32), comment="轮次标识")
    step: Mapped[int] = mapped_column(Integer, comment="调用序号")
    provider_id: Mapped[int] = mapped_column(BigInteger, comment="供应商编号")
    model_id: Mapped[int] = mapped_column(BigInteger, comment="模型编号")
    state: Mapped[str] = mapped_column(
        String(16).with_variant(String(16, collation="utf8mb4_bin"), "mysql"), comment="调用状态"
    )
    meter: Mapped[str] = mapped_column(
        String(12).with_variant(String(12, collation="utf8mb4_bin"), "mysql"), comment="计量口径"
    )
    input_tokens: Mapped[int | None] = mapped_column(Integer, comment="输入量")
    output_tokens: Mapped[int | None] = mapped_column(Integer, comment="输出量")
    elapsed_ms: Mapped[int | None] = mapped_column(Integer, comment="耗时（毫秒）")
    error_code: Mapped[int | None] = mapped_column(Integer, comment="错误码")

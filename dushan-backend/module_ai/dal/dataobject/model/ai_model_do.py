from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKeyConstraint,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.common.enums import StatusEnum
from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class AiModelDO(BaseDO):
    __tablename__ = "ai_model"
    __table_args__ = (
        ForeignKeyConstraint(["provider_id"], ["ai_provider.id"], name="fk_ai_model_provider"),
        CheckConstraint(
            "context_tokens BETWEEN 4096 AND 2097152", name="ck_ai_model_context_tokens"
        ),
        CheckConstraint(
            "output_tokens BETWEEN 64 AND 8192 AND output_tokens < context_tokens",
            name="ck_ai_model_output_tokens",
        ),
        CheckConstraint("status IN (0, 1)", name="ck_ai_model_status"),
        CheckConstraint("version BETWEEN 1 AND 2147483647", name="ck_ai_model_version"),
        UniqueConstraint(
            "provider_id", "remote_hash", "active_key", name="uq_ai_model_provider_id"
        ),
        {**BaseDO.__table_args__, "comment": "对话模型"},
    )

    provider_id: Mapped[int] = mapped_column(BigInteger, comment="供应商编号")
    remote_name: Mapped[str] = mapped_column(String(128), comment="远端模型名")
    remote_hash: Mapped[str] = mapped_column(String(64), comment="远端模型名摘要")
    name: Mapped[str] = mapped_column(String(64), comment="模型名称")
    context_tokens: Mapped[int] = mapped_column(Integer, comment="上下文长度")
    output_tokens: Mapped[int] = mapped_column(Integer, comment="输出上限")
    status: Mapped[int] = mapped_column(
        SmallInteger, default=StatusEnum.DISABLE.code, comment="启用状态"
    )
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger, BaseDO.active_key_computed(), comment="有效标记"
    )

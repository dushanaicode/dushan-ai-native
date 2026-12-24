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
    permission_type="user_scope", user_id_column="user_id", description="操作提案及回执员工范围"
)
class AiActionDO(BaseDO):
    __tablename__ = "ai_action"
    __table_args__ = (
        ForeignKeyConstraint(["message_id"], ["ai_message.id"], name="fk_ai_action_message"),
        CheckConstraint(
            "policy_version BETWEEN 1 AND 2147483647", name="ck_ai_action_policy_version"
        ),
        CheckConstraint(
            "state IN ('pending', 'executing', 'rejected', 'expired', 'succeeded', 'not_executed', 'rolled_back', 'failed', 'unknown')",
            name="ck_ai_action_state",
        ),
        CheckConstraint("decision IN ('approve', 'reject')", name="ck_ai_action_decision"),
        CheckConstraint(
            "outcome IN ('not_executed', 'rolled_back', 'committed', 'failed', 'unknown')",
            name="ck_ai_action_outcome",
        ),
        UniqueConstraint("message_id", name="uq_ai_action_message_id"),
        Index("ix_ai_action_user_id", "user_id", "state", "expires_at"),
        {**BaseDO.__table_args__, "comment": "操作提案及回执"},
    )

    message_id: Mapped[int] = mapped_column(BigInteger, comment="回复消息编号")
    user_id: Mapped[int] = mapped_column(BigInteger, comment="员工编号")
    family_hash: Mapped[str] = mapped_column(String(64), comment="登录族摘要")
    route_key: Mapped[str] = mapped_column(String(512), comment="接口键")
    definition_hash: Mapped[str] = mapped_column(String(64), comment="接口定义摘要")
    policy_version: Mapped[int] = mapped_column(Integer, comment="授权策略版本")
    args_cipher: Mapped[str] = mapped_column(
        Text().with_variant(LONGTEXT(), "mysql"), comment="规范命令密文"
    )
    args_kid: Mapped[str] = mapped_column(String(32), comment="密钥版本")
    argument_hash: Mapped[str] = mapped_column(String(64), comment="参数摘要")
    state: Mapped[str] = mapped_column(
        String(16).with_variant(String(16, collation="utf8mb4_bin"), "mysql"), comment="操作状态"
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime, comment="确认期限（UTC）")
    decision: Mapped[str | None] = mapped_column(
        String(8).with_variant(String(8, collation="utf8mb4_bin"), "mysql"), comment="本人决定"
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, comment="决策时间（UTC）")
    execute_until: Mapped[datetime | None] = mapped_column(DateTime, comment="执行截止时间（UTC）")
    outcome: Mapped[str | None] = mapped_column(
        String(16).with_variant(String(16, collation="utf8mb4_bin"), "mysql"), comment="提交结果"
    )
    target_request_id: Mapped[str | None] = mapped_column(String(32), comment="目标请求标识")
    error_message: Mapped[str | None] = mapped_column(String(255), comment="原接口公开业务提示")
    error_code: Mapped[int | None] = mapped_column(Integer, comment="错误码")

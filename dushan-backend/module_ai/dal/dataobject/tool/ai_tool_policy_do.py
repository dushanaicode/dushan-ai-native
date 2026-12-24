from sqlalchemy import CheckConstraint, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class AiToolPolicyDO(BaseDO):
    __tablename__ = "ai_tool_policy"
    __table_args__ = (
        CheckConstraint("scope_code = 'admin'", name="ck_ai_tool_policy_scope_code"),
        CheckConstraint("version BETWEEN 1 AND 2147483647", name="ck_ai_tool_policy_version"),
        UniqueConstraint("scope_code", name="uq_ai_tool_policy_scope_code"),
        {**BaseDO.__table_args__, "comment": "接口授权策略"},
    )

    scope_code: Mapped[str] = mapped_column(String(16), comment="授权范围")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")
    grants_json: Mapped[str] = mapped_column(
        Text().with_variant(LONGTEXT(), "mysql"), comment="完整授权集"
    )

from sqlalchemy import JSON, BigInteger, Boolean, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class BpmRuleDO(BaseDO):
    __tablename__ = "crm_bpm_rule"
    __table_args__ = (
        UniqueConstraint("biz_type", name="uq_bpm_rule_biz"),
        {**BaseDO.__table_args__, "comment": "标收审批规则"},
    )

    biz_type: Mapped[str] = mapped_column(String(32), nullable=False, comment="业务类型")
    version: Mapped[int] = mapped_column(Integer, nullable=False, comment="规则版本")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, comment="启用审批")
    first_user_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, comment="第一道审批人")
    threshold_fen: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, comment="加审分界点（分）"
    )
    second_user_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, comment="第二道审批人")
    cc_user_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, comment="结果抄送人")

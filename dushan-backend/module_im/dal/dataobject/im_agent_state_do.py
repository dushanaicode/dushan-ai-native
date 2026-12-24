from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class ImAgentStateDO(BaseDO):
    __tablename__ = "im_agent_state"
    __table_args__ = (
        UniqueConstraint("agent_id", name="uq_im_agent"),
        Index("ix_im_lease", "accepting", "lease_until"),
        {**BaseDO.__table_args__, "comment": "客服在岗租约"},
    )

    agent_id: Mapped[int] = mapped_column(BigInteger, comment="员工 ID")
    accepting: Mapped[bool] = mapped_column(Boolean, comment="在岗")
    lease_until: Mapped[datetime] = mapped_column(DateTime, comment="租约截止（UTC）")
    lease_version: Mapped[int] = mapped_column(Integer, comment="租约代次")
    family_tag: Mapped[str] = mapped_column(String(64), comment="当班会话族摘要")
    last_assigned_no: Mapped[int | None] = mapped_column(BigInteger, comment="最近接手次序")

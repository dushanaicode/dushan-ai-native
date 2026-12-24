from datetime import datetime
from typing import Literal

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class BpmTaskDO(BaseDO):
    __tablename__ = "crm_bpm_task"
    __table_args__ = (
        ForeignKeyConstraint(["instance_id"], ["crm_bpm_instance.id"], name="fk_bpm_task_inst"),
        UniqueConstraint("instance_id", "step_no", "assignee_id", name="uq_bpm_task_assignee"),
        Index("ix_bpm_task_todo", "assignee_id", "status", "create_time", "id"),
        Index("ix_bpm_task_done", "assignee_id", "status", "finished_at", "id"),
        {**BaseDO.__table_args__, "comment": "标收审批任务"},
    )

    instance_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="审批实例编号")
    step_no: Mapped[int] = mapped_column(SmallInteger, nullable=False, comment="审批步骤")
    assignee_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="受派人")
    status: Mapped[Literal["PENDING", "APPROVED", "REJECTED", "CANCELLED"]] = mapped_column(
        String(16), nullable=False, comment="任务状态"
    )
    opinion: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="办理意见")
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="结束时间（UTC）"
    )

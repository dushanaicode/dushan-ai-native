from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class BpmInstanceDO(BaseDO):
    __tablename__ = "crm_bpm_instance"
    __table_args__ = (
        ForeignKeyConstraint(
            ["receivable_id"], ["crm_receivable.id"], name="fk_bpm_inst_receivable"
        ),
        UniqueConstraint("starter_id", "request_id", name="uq_bpm_inst_request"),
        UniqueConstraint("biz_type", "receivable_id", "active_slot", name="uq_bpm_inst_slot"),
        Index("ix_bpm_inst_starter", "starter_id", "create_time", "id"),
        Index("ix_bpm_inst_receivable", "receivable_id"),
        {**BaseDO.__table_args__, "comment": "标收审批申请"},
    )

    biz_type: Mapped[str] = mapped_column(String(32), nullable=False, comment="业务类型")
    receivable_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="应收款编号")
    starter_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="发起人")
    request_id: Mapped[str] = mapped_column(String(36), nullable=False, comment="送审请求标识")
    rule_version: Mapped[int] = mapped_column(Integer, nullable=False, comment="送审规则版本")
    threshold_fen: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, comment="加审分界点（分）"
    )
    second_user_ids: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, comment="命中的第二道审批人"
    )
    cc_user_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, comment="结果抄送人")
    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="档案编号")
    customer_name: Mapped[str] = mapped_column(
        String(128), nullable=False, comment="送审时客户名称"
    )
    entry_no: Mapped[str] = mapped_column(String(36), nullable=False, comment="登记单号")
    title: Mapped[str] = mapped_column(String(128), nullable=False, comment="收款事项")
    amount_fen: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="人民币金额（分）")
    due_date: Mapped[date] = mapped_column(Date, nullable=False, comment="应收日")
    status: Mapped[str] = mapped_column(String(16), nullable=False, comment="审批状态")
    current_step: Mapped[int | None] = mapped_column(
        SmallInteger, nullable=True, comment="当前步骤"
    )
    active_slot: Mapped[int] = mapped_column(
        BigInteger, nullable=False, comment="在途为零，结束后为实例编号"
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="结束时间（UTC）"
    )
    end_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="最终操作人")
    end_reason: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="异常终止原因"
    )

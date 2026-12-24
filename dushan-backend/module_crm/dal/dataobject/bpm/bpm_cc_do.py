from sqlalchemy import BigInteger, ForeignKeyConstraint, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class BpmCcDO(BaseDO):
    __tablename__ = "crm_bpm_cc"
    __table_args__ = (
        ForeignKeyConstraint(["instance_id"], ["crm_bpm_instance.id"], name="fk_bpm_cc_inst"),
        UniqueConstraint("instance_id", "user_id", name="uq_bpm_cc_user"),
        Index("ix_bpm_cc_user", "user_id", "create_time", "id"),
        {**BaseDO.__table_args__, "comment": "标收审批结果抄送"},
    )

    instance_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="审批实例编号")
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="抄送人")

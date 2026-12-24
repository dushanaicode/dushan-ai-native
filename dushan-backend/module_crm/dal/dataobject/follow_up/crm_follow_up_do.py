from datetime import date

from sqlalchemy import BigInteger, Date, ForeignKeyConstraint, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class CrmFollowUpDO(BaseDO):
    """跟进记录。"""

    __tablename__ = "crm_follow_up"
    __table_args__ = (
        ForeignKeyConstraint(
            ["customer_id"], ["crm_customer.id"], name="fk_crm_follow_up_customer"
        ),
        Index("ix_crm_follow_up_customer", "customer_id", "create_time", "id"),
        {**BaseDO.__table_args__, "comment": "跟进记录"},
    )

    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="档案编号")
    content: Mapped[str] = mapped_column(String(1000), nullable=False, comment="跟进内容")
    next_follow_date: Mapped[date | None] = mapped_column(
        Date, nullable=True, comment="当次约定的回访日"
    )

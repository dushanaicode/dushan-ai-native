from sqlalchemy import BigInteger, ForeignKeyConstraint, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class CrmContactDO(BaseDO):
    """联系人。"""

    __tablename__ = "crm_contact"
    __table_args__ = (
        ForeignKeyConstraint(["customer_id"], ["crm_customer.id"], name="fk_crm_contact_customer"),
        Index("ix_crm_contact_customer", "customer_id", "id"),
        {**BaseDO.__table_args__, "comment": "联系人"},
    )

    customer_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="档案编号")
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="姓名")
    contact_method: Mapped[str] = mapped_column(String(128), nullable=False, comment="联系方式")

from sqlalchemy import Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class PayAppDO(BaseDO):
    __tablename__ = "pay_app"
    __table_args__ = (
        UniqueConstraint("app_code", name="uq_pay_app_app_code"),
        Index("ix_pay_app_status", "status", "id"),
        {**BaseDO.__table_args__, "comment": "支付应用"},
    )

    app_code: Mapped[str] = mapped_column(String(32), comment="应用代码")
    name: Mapped[str] = mapped_column(String(64), comment="名称")
    status: Mapped[int] = mapped_column(Integer, comment="启用状态")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")

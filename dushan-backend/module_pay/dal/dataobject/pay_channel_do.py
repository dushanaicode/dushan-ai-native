from sqlalchemy import BigInteger, ForeignKeyConstraint, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class PayChannelDO(BaseDO):
    __tablename__ = "pay_channel"
    __table_args__ = (
        ForeignKeyConstraint(["app_id"], ["pay_app.id"], name="fk_pay_channel_app"),
        UniqueConstraint("app_id", "product", name="uq_pay_channel_product"),
        Index("ix_pay_channel_app_id", "app_id", "status", "id"),
        {**BaseDO.__table_args__, "comment": "渠道绑定"},
    )

    app_id: Mapped[int] = mapped_column(BigInteger, comment="应用ID")
    product: Mapped[str] = mapped_column(String(16), comment="渠道产品")
    merchant_no: Mapped[str] = mapped_column(String(64), comment="商户号")
    gateway_app_id: Mapped[str] = mapped_column(String(64), comment="渠道应用号")
    credential_ref: Mapped[str] = mapped_column(String(64), comment="凭据引用")
    status: Mapped[int] = mapped_column(Integer, comment="启用状态")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")

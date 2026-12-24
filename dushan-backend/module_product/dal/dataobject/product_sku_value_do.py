from sqlalchemy import BigInteger, CheckConstraint, Index, SmallInteger, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class ProductSkuValueDO(BaseDO):
    __tablename__ = "product_sku_value"
    __table_args__ = (
        CheckConstraint("sku_id > 0", name="ck_pd_sku_value_sku_id"),
        CheckConstraint("property_id > 0", name="ck_pd_sku_value_property_id"),
        CheckConstraint("value_id > 0", name="ck_pd_sku_value_value_id"),
        UniqueConstraint("sku_id", "property_id", "active_key", name="uq_pd_sku_value_spec"),
        Index("ix_pd_sku_value_value", "value_id", "sku_id"),
        {**BaseDO.__table_args__, "comment": "SKU 规格值"},
    )

    sku_id: Mapped[int] = mapped_column(BigInteger, comment="SKU编号")
    property_id: Mapped[int] = mapped_column(BigInteger, comment="属性编号")
    value_id: Mapped[int] = mapped_column(BigInteger, comment="规格值编号")
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger, BaseDO.active_key_computed(), comment="有效标记"
    )

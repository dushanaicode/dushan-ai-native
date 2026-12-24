from sqlalchemy import BigInteger, CheckConstraint, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class ProductPropertyValueDO(BaseDO):
    __tablename__ = "product_property_value"
    __table_args__ = (
        CheckConstraint("property_id > 0", name="ck_pd_property_value_property_id"),
        UniqueConstraint("property_id", "name", "active_key", name="uq_pd_property_value_name"),
        {**BaseDO.__table_args__, "comment": "规格值"},
    )

    property_id: Mapped[int] = mapped_column(BigInteger, comment="属性编号")
    name: Mapped[str] = mapped_column(String(64), comment="名称")
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger, BaseDO.active_key_computed(), comment="有效标记"
    )

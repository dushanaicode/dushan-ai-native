from sqlalchemy import CheckConstraint, Integer, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class ProductPropertyDO(BaseDO):
    __tablename__ = "product_property"
    __table_args__ = (
        CheckConstraint("version BETWEEN 1 AND 2147483647", name="ck_pd_property_version"),
        UniqueConstraint("name", "active_key", name="uq_pd_property_name"),
        {**BaseDO.__table_args__, "comment": "规格属性"},
    )

    name: Mapped[str] = mapped_column(String(64), comment="名称")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger, BaseDO.active_key_computed(), comment="有效标记"
    )

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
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
class ProductCategoryDO(BaseDO):
    __tablename__ = "product_category"
    __table_args__ = (
        CheckConstraint("parent_id >= 0", name="ck_pd_category_parent_id"),
        CheckConstraint("sort BETWEEN 0 AND 2147483647", name="ck_pd_category_sort"),
        CheckConstraint("status IN (0, 1)", name="ck_pd_category_status"),
        CheckConstraint("version BETWEEN 1 AND 2147483647", name="ck_pd_category_version"),
        UniqueConstraint("parent_id", "name", "active_key", name="uq_pd_category_name"),
        Index("ix_pd_category_tree", "parent_id", "sort", "id"),
        {**BaseDO.__table_args__, "comment": "商品分类"},
    )

    parent_id: Mapped[int] = mapped_column(BigInteger, comment="父分类编号（一级为0）")
    name: Mapped[str] = mapped_column(String(64), comment="名称")
    image_url: Mapped[str | None] = mapped_column(String(255), comment="图片地址")
    sort: Mapped[int] = mapped_column(Integer, comment="排序")
    status: Mapped[int] = mapped_column(SmallInteger, comment="启用状态")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger, BaseDO.active_key_computed(), comment="有效标记"
    )

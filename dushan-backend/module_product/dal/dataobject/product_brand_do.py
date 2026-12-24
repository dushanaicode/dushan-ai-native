from sqlalchemy import CheckConstraint, Index, Integer, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class ProductBrandDO(BaseDO):
    __tablename__ = "product_brand"
    __table_args__ = (
        CheckConstraint("sort BETWEEN 0 AND 2147483647", name="ck_pd_brand_sort"),
        CheckConstraint("status IN (0, 1)", name="ck_pd_brand_status"),
        CheckConstraint("version BETWEEN 1 AND 2147483647", name="ck_pd_brand_version"),
        UniqueConstraint("name", "active_key", name="uq_pd_brand_name"),
        Index("ix_pd_brand_list", "status", "sort", "id"),
        {**BaseDO.__table_args__, "comment": "商品品牌"},
    )

    name: Mapped[str] = mapped_column(String(64), comment="名称")
    logo_url: Mapped[str | None] = mapped_column(String(255), comment="品牌标志地址")
    sort: Mapped[int] = mapped_column(Integer, comment="排序")
    status: Mapped[int] = mapped_column(SmallInteger, comment="启用状态")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger, BaseDO.active_key_computed(), comment="有效标记"
    )

from sqlalchemy import BigInteger, CheckConstraint, Index, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class ProductSpuDO(BaseDO):
    __tablename__ = "product_spu"
    __table_args__ = (
        CheckConstraint("category_id > 0", name="ck_pd_spu_category_id"),
        CheckConstraint("brand_id > 0", name="ck_pd_spu_brand_id"),
        CheckConstraint("fulfillment_type IN ('MANUAL', 'EXPRESS')", name="ck_pd_spu_fulfillment"),
        CheckConstraint("sort BETWEEN 0 AND 2147483647", name="ck_pd_spu_sort"),
        CheckConstraint("status IN (0, 1)", name="ck_pd_spu_status"),
        CheckConstraint("version BETWEEN 1 AND 2147483647", name="ck_pd_spu_version"),
        Index("ix_pd_spu_list", "status", "sort", "id"),
        Index("ix_pd_spu_category", "category_id", "status", "sort", "id"),
        Index("ix_pd_spu_brand", "brand_id", "status", "id"),
        {**BaseDO.__table_args__, "comment": "商品"},
    )

    name: Mapped[str] = mapped_column(String(128), comment="名称")
    category_id: Mapped[int] = mapped_column(BigInteger, comment="二级分类编号")
    brand_id: Mapped[int | None] = mapped_column(BigInteger, comment="品牌编号")
    fulfillment_type: Mapped[str] = mapped_column(String(16), comment="交付方式")
    description: Mapped[str | None] = mapped_column(Text, comment="纯文本描述")
    sort: Mapped[int] = mapped_column(Integer, comment="排序")
    status: Mapped[int] = mapped_column(SmallInteger, comment="上架状态")
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")

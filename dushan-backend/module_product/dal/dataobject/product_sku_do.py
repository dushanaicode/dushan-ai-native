from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    column,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class ProductSkuDO(BaseDO):
    __tablename__ = "product_sku"
    __table_args__ = (
        CheckConstraint("spu_id > 0", name="ck_pd_sku_spu_id"),
        CheckConstraint("price_fen BETWEEN 1 AND 9999999999", name="ck_pd_sku_price_fen"),
        CheckConstraint(
            "market_price_fen BETWEEN 0 AND 9999999999", name="ck_pd_sku_market_price_fen"
        ),
        CheckConstraint("cost_price_fen BETWEEN 0 AND 9999999999", name="ck_pd_sku_cost_price_fen"),
        CheckConstraint("stock BETWEEN 0 AND 2147483647", name="ck_pd_sku_stock"),
        CheckConstraint("reserved_stock BETWEEN 0 AND stock", name="ck_pd_sku_reserved"),
        UniqueConstraint("spu_id", "spec_key", "active_key", name="uq_pd_sku_spec"),
        UniqueConstraint("barcode", "barcode_active_key", name="uq_pd_sku_barcode"),
        {**BaseDO.__table_args__, "comment": "商品规格组合"},
    )

    spu_id: Mapped[int] = mapped_column(BigInteger, comment="商品编号")
    spec_key: Mapped[str] = mapped_column(String(120), comment="按属性编号排序的组合键")
    price_fen: Mapped[int] = mapped_column(BigInteger, comment="售价（分）")
    market_price_fen: Mapped[int | None] = mapped_column(BigInteger, comment="市场价（分）")
    cost_price_fen: Mapped[int | None] = mapped_column(BigInteger, comment="成本价（分）")
    stock: Mapped[int] = mapped_column(Integer, comment="实有量（件）")
    reserved_stock: Mapped[int] = mapped_column(Integer, comment="占用量（件）")
    barcode: Mapped[str | None] = mapped_column(String(64), comment="条码")
    image_url: Mapped[str | None] = mapped_column(String(255), comment="图片地址")
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger, BaseDO.active_key_computed(), comment="有效标记"
    )
    barcode_active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(column("barcode").is_not(None)),
        comment="有效非空条码标记",
    )

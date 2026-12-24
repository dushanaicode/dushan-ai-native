from sqlalchemy import BigInteger, CheckConstraint, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class ProductSpuImageDO(BaseDO):
    __tablename__ = "product_spu_image"
    __table_args__ = (
        CheckConstraint("spu_id > 0", name="ck_pd_spu_image_spu_id"),
        CheckConstraint("position BETWEEN 0 AND 8", name="ck_pd_spu_image_position"),
        UniqueConstraint("spu_id", "position", "active_key", name="uq_pd_spu_image_pos"),
        {**BaseDO.__table_args__, "comment": "商品图片"},
    )

    spu_id: Mapped[int] = mapped_column(BigInteger, comment="商品编号")
    position: Mapped[int] = mapped_column(SmallInteger, comment="图片顺序（0为主图）")
    image_url: Mapped[str] = mapped_column(String(255), comment="图片地址")
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger, BaseDO.active_key_computed(), comment="有效标记"
    )

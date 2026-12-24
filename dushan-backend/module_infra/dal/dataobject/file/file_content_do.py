from sqlalchemy import (
    BigInteger,
    ForeignKeyConstraint,
    LargeBinary,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import LONGBLOB
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class FileContentDO(BaseDO):
    __tablename__ = "infra_file_content"
    __table_args__ = (
        ForeignKeyConstraint(
            ["config_id"],
            ["infra_file_config.id"],
            name="fk_infra_file_content_config_id",
        ),
        UniqueConstraint("config_id", "path", "active_key", name="uq_infra_file_content_active_0"),
        {**BaseDO.__table_args__, **{"comment": "文件内容表"}},
    )

    config_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="配置编号")
    path: Mapped[str] = mapped_column(
        String(255).with_variant(String(255, collation="utf8mb4_bin"), "mysql", "oceanbase"),
        nullable=False,
        comment="路径，即文件名",
    )
    content: Mapped[bytes] = mapped_column(
        LargeBinary().with_variant(LONGBLOB(), "mysql"), nullable=False, comment="文件内容"
    )

    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅有效记录参与业务唯一约束",
    )

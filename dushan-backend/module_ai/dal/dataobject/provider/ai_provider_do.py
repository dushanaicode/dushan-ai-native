from sqlalchemy import CheckConstraint, Integer, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.common.enums import StatusEnum
from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class AiProviderDO(BaseDO):
    __tablename__ = "ai_provider"
    __table_args__ = (
        CheckConstraint("status IN (0, 1)", name="ck_ai_provider_status"),
        CheckConstraint("version BETWEEN 1 AND 2147483647", name="ck_ai_provider_version"),
        UniqueConstraint("code", "active_key", name="uq_ai_provider_code"),
        {**BaseDO.__table_args__, "comment": "模型供应商"},
    )

    code: Mapped[str] = mapped_column(String(32), comment="编码")
    name: Mapped[str] = mapped_column(String(64), comment="供应商名称")
    protocol: Mapped[str] = mapped_column(String(32), comment="协议")
    base_url: Mapped[str] = mapped_column(String(255), comment="规范地址")
    key_cipher: Mapped[str] = mapped_column(Text, comment="凭据密文")
    key_kid: Mapped[str] = mapped_column(String(32), comment="密钥版本")
    status: Mapped[int] = mapped_column(
        SmallInteger, default=StatusEnum.DISABLE.code, comment="启用状态"
    )
    version: Mapped[int] = mapped_column(Integer, default=1, comment="版本")
    active_key: Mapped[int | None] = mapped_column(
        SmallInteger, BaseDO.active_key_computed(), comment="有效标记"
    )

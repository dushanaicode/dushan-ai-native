from sqlalchemy import BigInteger, ForeignKeyConstraint, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class ImParticipantDO(BaseDO):
    __tablename__ = "im_participant"
    __table_args__ = (
        ForeignKeyConstraint(["conversation_id"], ["im_conversation.id"], name="fk_im_part_conv"),
        UniqueConstraint("conversation_id", "domain", "account_id", name="uq_im_part_member"),
        Index("ix_im_part_account", "domain", "account_id", "conversation_id"),
        {**BaseDO.__table_args__, "comment": "IM 参与人"},
    )

    conversation_id: Mapped[int] = mapped_column(BigInteger, comment="会话 ID")
    domain: Mapped[str] = mapped_column(String(6), comment="账号域")
    account_id: Mapped[int] = mapped_column(BigInteger, comment="账号 ID")

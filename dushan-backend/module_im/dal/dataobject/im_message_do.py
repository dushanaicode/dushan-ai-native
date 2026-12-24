from sqlalchemy import BigInteger, ForeignKeyConstraint, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class ImMessageDO(BaseDO):
    __tablename__ = "im_message"
    __table_args__ = (
        ForeignKeyConstraint(["conversation_id"], ["im_conversation.id"], name="fk_im_msg_conv"),
        ForeignKeyConstraint(
            ["conversation_id", "sender_domain", "sender_id"],
            [
                "im_participant.conversation_id",
                "im_participant.domain",
                "im_participant.account_id",
            ],
            name="fk_im_msg_sender",
        ),
        UniqueConstraint("conversation_id", "seq", name="uq_im_msg_seq"),
        UniqueConstraint("sender_domain", "sender_id", "request_id", name="uq_im_msg_request"),
        {**BaseDO.__table_args__, "comment": "IM 消息"},
    )

    conversation_id: Mapped[int] = mapped_column(BigInteger, comment="会话 ID")
    seq: Mapped[int] = mapped_column(BigInteger, comment="会话内序号")
    sender_domain: Mapped[str] = mapped_column(String(6), comment="发送账号域")
    sender_id: Mapped[int] = mapped_column(BigInteger, comment="发送账号 ID")
    request_id: Mapped[str] = mapped_column(String(36), comment="发送请求 UUID")
    text: Mapped[str] = mapped_column(Text, comment="纯文字原文")

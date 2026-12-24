from sqlalchemy import BigInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class ImConversationDO(BaseDO):
    __tablename__ = "im_conversation"
    __table_args__ = (
        UniqueConstraint("scope_key", name="uq_im_conv_scope"),
        {**BaseDO.__table_args__, "comment": "IM 会话"},
    )

    scope_key: Mapped[str] = mapped_column(String(46), comment="单聊或会员客服唯一键")
    last_seq: Mapped[int] = mapped_column(BigInteger, comment="最后提交序号")

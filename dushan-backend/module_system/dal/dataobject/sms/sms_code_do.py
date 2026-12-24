from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class SmsCodeDO(BaseDO):
    __tablename__ = "system_sms_code"
    __table_args__ = ({**BaseDO.__table_args__, **{"comment": "手机验证码表"}},)

    mobile: Mapped[str] = mapped_column(String(11), nullable=False, comment="手机号")
    code_digest: Mapped[str] = mapped_column(String(64), nullable=False, comment="验证码校验摘要")
    code_salt: Mapped[str] = mapped_column(String(32), nullable=False, comment="验证码摘要盐值")
    user_type: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, comment="用户类型（枚举）【UserTypeEnum】"
    )
    user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="绑定主体编号")
    credential_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="绑定凭据版本"
    )
    create_ip: Mapped[str] = mapped_column(String(64), nullable=False, comment="创建 IP")
    scene: Mapped[int] = mapped_column(SmallInteger, nullable=False, comment="发送场景")
    expires_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, comment="过期时间（UTC）"
    )
    today_index: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, comment="今日发送的第几条"
    )
    is_debug: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, comment="是否调试验证码"
    )
    invalidated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, comment="是否已作废"
    )
    used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, comment="是否使用")
    used_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="使用时间")
    used_ip: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="使用 IP")

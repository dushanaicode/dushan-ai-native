from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    column,
)
from sqlalchemy.orm import Mapped, mapped_column

from framework.common.enums import StatusEnum
from framework.starter_data_permission.public import public_data
from framework.starter_database.public import BaseDO


@public_data()
class MemberUserDO(BaseDO):
    """会员用户表 DO。"""

    __tablename__ = "member_user"
    __table_args__ = (
        UniqueConstraint("mobile", "mobile_active_key", name="uq_member_user_mobile"),
        UniqueConstraint("email", "email_active_key", name="uq_member_user_email"),
        UniqueConstraint("username", "username_active_key", name="uq_member_user_username"),
        Index("ix_member_user_level", "level_id"),
        Index("ix_member_user_group", "group_id"),
        Index("ix_member_user_status", "status", "create_time"),
        {**BaseDO.__table_args__, "comment": "会员用户表"},
    )

    username: Mapped[str | None] = mapped_column(String(30), nullable=True, comment="会员用户名")
    mobile: Mapped[str | None] = mapped_column(String(20), nullable=True, comment="手机号码")
    email: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="邮箱")
    password: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="加密后的密码")
    status: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=StatusEnum.ENABLE.code,
        comment="开启状态（1-启用，0-禁用）",
    )
    credential_revision: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        comment="凭据版本，改密或账号状态变化时递增",
    )
    register_ip: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="注册 IP")
    register_terminal: Mapped[int | None] = mapped_column(
        SmallInteger, nullable=True, comment="注册终端，参见 TerminalEnum"
    )
    login_ip: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="最后登录 IP")
    login_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True, comment="最后登录时间（UTC）"
    )
    deletion_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True, comment="注销申请时间（UTC）"
    )
    deletion_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True, comment="注销完成时间（UTC）"
    )
    nickname: Mapped[str | None] = mapped_column(String(30), nullable=True, comment="会员昵称")
    avatar: Mapped[str | None] = mapped_column(String(512), nullable=True, comment="会员头像")
    name: Mapped[str | None] = mapped_column(String(30), nullable=True, comment="真实姓名")
    sex: Mapped[int | None] = mapped_column(SmallInteger, nullable=True, comment="性别")
    birthday: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True, comment="出生日期（UTC）"
    )
    area_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="所在地编号")
    mark: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="会员备注")
    point: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="积分余额")
    tag_ids: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, comment="会员标签编号列表（JSON 数组）"
    )
    level_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="会员等级编号")
    experience: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="会员经验")
    group_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="会员分组编号")
    mobile_active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(column("mobile").is_not(None)),
        comment="仅未删除且非空手机号参与唯一约束",
    )
    email_active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(column("email").is_not(None)),
        comment="仅未删除且非空邮箱参与唯一约束",
    )
    username_active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(column("username").is_not(None)),
        comment="仅未删除且非空用户名参与唯一约束",
    )

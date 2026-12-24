from typing import Any

from sqlalchemy import JSON, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from framework.common.enums import StatusEnum
from framework.starter_data_permission.public import public_data
from framework.starter_database.model.empty_json_object import EmptyJsonObject
from framework.starter_database.public import BaseDO


@public_data()
class SocialClientDO(BaseDO):
    __tablename__ = "system_social_client"
    __table_args__ = (
        UniqueConstraint(
            "social_type", "user_type", "active_key", name="uq_system_social_client_active_0"
        ),
        {**BaseDO.__table_args__, **{"comment": "社交客户端表"}},
    )

    name: Mapped[str] = mapped_column(String(255), nullable=False, comment="应用名")
    social_type: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, comment="社交平台的类型【SocialTypeEnum】"
    )
    user_type: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, comment="用户类型（枚举）【UserTypeEnum】"
    )
    client_id: Mapped[str] = mapped_column(String(255), nullable=False, comment="客户端编号")
    client_secret: Mapped[str] = mapped_column(
        Text, nullable=False, comment="客户端密钥，支付宝等渠道存放 PEM 私钥"
    )
    agent_id: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="代理编号")
    auth_config: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default=EmptyJsonObject(), comment="认证配置，JSON格式"
    )
    status: Mapped[int] = mapped_column(
        SmallInteger, default=StatusEnum.ENABLE.code, comment="开启状态（1-启用，0-禁用）"
    )

    active_key: Mapped[int | None] = mapped_column(
        SmallInteger,
        BaseDO.active_key_computed(),
        comment="仅有效记录参与业务唯一约束",
    )

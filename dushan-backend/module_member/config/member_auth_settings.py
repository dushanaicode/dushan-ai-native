from pydantic import Field

from framework.starter_config.public import (
    ConfigModel,
    ConfigSourceEnum,
    config_model,
)


@config_model(
    "member_auth",
    env_prefix="MEMBER_AUTH_",
    sources=(ConfigSourceEnum.ENVIRONMENT, ConfigSourceEnum.YAML),
)
class MemberAuthSettings(ConfigModel):
    """会员认证部署配置，部署默认值统一维护在 application.yaml。"""

    default_client_id: str = Field(min_length=1)
    refresh_cookie_name: str = Field(min_length=1)
    refresh_cookie_secure: bool

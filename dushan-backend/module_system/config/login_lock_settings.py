from typing import Literal

from pydantic import Field

from framework.starter_config.public import ConfigModel, ConfigSourceEnum, config_model


@config_model(
    "login_lock",
    env_prefix="LOGIN_LOCK_",
    sources=(ConfigSourceEnum.ENVIRONMENT, ConfigSourceEnum.YAML),
)
class LoginLockSettings(ConfigModel):
    enabled: bool
    scope: Literal["username", "username_ip"]
    max_failures: int = Field(strict=True, gt=0)
    failure_window_seconds: int = Field(strict=True, gt=0)
    lock_seconds: int = Field(strict=True, gt=0)

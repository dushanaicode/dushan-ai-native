from pathlib import Path

from pydantic import Field, field_validator

from framework.starter_config.public import ConfigModel, ConfigSourceEnum, config_model
from framework.starter_security.public import PasswordEncoder


@config_model(
    "password_policy",
    env_prefix="PASSWORD_POLICY_",
    sources=(ConfigSourceEnum.ENVIRONMENT, ConfigSourceEnum.YAML),
)
class PasswordPolicySettings(ConfigModel):
    min_length: int = Field(strict=True, ge=8, le=PasswordEncoder.MAX_BYTES)
    weak_password_check_enabled: bool
    weak_password_file: Path | None
    force_change_on_import: bool
    force_change_on_admin_create: bool
    force_change_on_admin_reset: bool

    @field_validator("weak_password_file")
    @classmethod
    def validate_weak_password_file(cls, path: Path | None) -> Path | None:
        if path is not None:
            if not path.is_absolute():
                raise ValueError("weak_password_file 必须是绝对路径")
            try:
                with path.open(encoding="utf-8"):
                    pass
            except OSError as error:
                raise ValueError("weak_password_file 必须存在且可读") from error
        return path

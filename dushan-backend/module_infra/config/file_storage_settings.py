from pathlib import Path

from pydantic import field_validator

from framework.starter_config.public import ConfigModel, ConfigSourceEnum, config_model


@config_model(
    "infra_file_storage",
    env_prefix="INFRA_FILE_STORAGE_",
    sources=(ConfigSourceEnum.ENVIRONMENT, ConfigSourceEnum.YAML),
)
class FileStorageSettings(ConfigModel):
    local_root_dir: str

    @field_validator("local_root_dir")
    @classmethod
    def validate_local_root_dir(cls, value: str) -> str:
        value = value.strip()
        if not value or "\x00" in value:
            raise ValueError("local_root_dir 不能为空且不得包含空字符")
        return value

    def resolved_local_root(self) -> Path:
        return Path(self.local_root_dir).resolve()

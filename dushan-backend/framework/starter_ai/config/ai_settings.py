import base64
import re
from typing import Self

from pydantic import ConfigDict, Field, SecretStr, field_validator, model_validator

from framework.starter_ai.core.ai_network_guard import AiNetworkGuard
from framework.starter_config.config.config_model import ConfigModel
from framework.starter_config.decorators.config_decorator import config_model
from framework.starter_config.definitions.enums.config_source_enum import ConfigSourceEnum


@config_model(
    "ai",
    env_prefix="NATIVE_AI_",
    sources=(ConfigSourceEnum.ENVIRONMENT, ConfigSourceEnum.YAML),
    field_sources={
        "master_keys": (ConfigSourceEnum.ENVIRONMENT,),
        "active_kid": (ConfigSourceEnum.ENVIRONMENT,),
    },
)
class AiSettings(ConfigModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    enabled: bool
    master_keys: dict[str, SecretStr] | None = Field(repr=False, exclude=True)
    active_kid: str | None
    private_origins: list[str]

    @model_validator(mode="before")
    @classmethod
    def disabled_key_ring(cls, values: object) -> object:
        # 禁用时不注入两个环境变量。字段限定来源后，配置层不会转交 YAML 的 null。
        if (
            isinstance(values, dict)
            and "enabled" in values
            and values["enabled"] in (False, "false")
            and not {"master_keys", "active_kid"}.intersection(values)
        ):
            return {**values, "master_keys": None, "active_kid": None}
        return values

    @field_validator("private_origins")
    @classmethod
    def check_origins(cls, origins: list[str]) -> list[str]:
        normalized = [AiNetworkGuard.normalize(item, origin=True) for item in origins]
        if len(normalized) != len(set(normalized)):
            raise ValueError("内网源重复")
        return normalized

    @model_validator(mode="after")
    def check_keys(self) -> Self:
        if not self.enabled:
            if self.master_keys is not None or self.active_kid is not None:
                raise ValueError("禁用时不得注入主密钥")
            return self
        if not self.master_keys or self.active_kid not in self.master_keys:
            raise ValueError("缺少有效的活动主密钥")
        seen = set()
        for kid, secret in self.master_keys.items():
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", kid):
                raise ValueError("主密钥版本非法")
            value = secret.get_secret_value()
            try:
                raw = base64.b64decode(value, validate=True)
            except ValueError:
                raise ValueError("主密钥格式非法") from None
            if len(raw) != 32 or base64.b64encode(raw).decode("ascii") != value or raw in seen:
                raise ValueError("主密钥长度、编码或唯一性不符合要求")
            seen.add(raw)
        return self

from typing import Literal

from pydantic import SecretStr, ValidationInfo, field_validator, model_validator

from framework.starter_config.public import ConfigModel, ConfigSourceEnum, config_model


@config_model(
    "im",
    env_prefix="NATIVE_IM_",
    sources=(ConfigSourceEnum.ENVIRONMENT, ConfigSourceEnum.YAML),
)
class ImSettings(ConfigModel):
    ws_mode: Literal["direct", "gateway"]
    gateway_token: SecretStr | None
    signing_secret: SecretStr | None

    @model_validator(mode="before")
    @classmethod
    def allow_direct_without_credentials(cls, data: object) -> object:
        # 配置框架禁止字段默认值，只有显式 direct 才允许省略网关凭据。
        match data:
            case {"ws_mode": "direct"}:
                return {"gateway_token": None, "signing_secret": None, **data}
        return data

    @field_validator("gateway_token", "signing_secret")
    @classmethod
    def validate_gateway(cls, value: SecretStr | None, info: ValidationInfo):
        # Pydantic 不会把未通过校验的前序字段放入 data。
        if "ws_mode" in info.data and info.data["ws_mode"] == "gateway":
            if value is None or len(value.get_secret_value().encode()) < 32:
                raise ValueError("网关凭据必须至少 32 字节")
            if info.field_name == "gateway_token":
                token = value.get_secret_value()
                if not token.isascii() or not token.isprintable() or token.strip() != token:
                    raise ValueError("网关凭据必须可用于 HTTP 请求头")
            elif "gateway_token" in info.data and info.data["gateway_token"] == value:
                raise ValueError("网关服务凭据和签名密钥必须独立")
        return value

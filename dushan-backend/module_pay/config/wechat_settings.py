from typing import Literal

from pydantic import Field, SecretStr, field_validator

from module_pay.config.credential_settings import CredentialSettings, Material


class WechatSettings(CredentialSettings):
    product: Literal["WX_NATIVE"]
    certificate_serial: str = Field(pattern=r"^[0-9A-F]{1,64}$")
    merchant_certificate: Material
    private_key: Material
    api_v3_key: Material
    platform_key_id: str = Field(pattern=r"^PUB_KEY_ID_[0-9]+$")
    platform_public_key: Material

    @field_validator("api_v3_key")
    @classmethod
    def check_size(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().encode("utf-8")) != 32:
            raise ValueError("pay.credentials.api_v3_key")
        return value

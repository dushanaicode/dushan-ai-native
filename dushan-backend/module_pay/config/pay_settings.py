from typing import Annotated, Self
from urllib.parse import urlsplit

from pydantic import ConfigDict, Field, StrictBool, field_validator, model_validator

from framework.starter_config.public import ConfigModel, ConfigSourceEnum, config_model
from module_pay.config.alipay_settings import AlipaySettings
from module_pay.config.credential_settings import Mode
from module_pay.config.mock_settings import MockSettings
from module_pay.config.wechat_settings import WechatSettings

Credential = Annotated[
    WechatSettings | AlipaySettings | MockSettings, Field(discriminator="product")
]
Limit = Annotated[int, Field(strict=True, gt=0)]
Timeout = Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]


@config_model(
    "pay", env_prefix="NATIVE_PAY_", sources=(ConfigSourceEnum.ENVIRONMENT, ConfigSourceEnum.YAML)
)
class PaySettings(ConfigModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    mode: Mode
    mock_enabled: StrictBool
    credentials: tuple[Credential, ...] = Field(repr=False, exclude=True)
    callback_origin: str | None
    connect_timeout_seconds: Timeout
    read_timeout_seconds: Timeout
    write_timeout_seconds: Timeout
    pool_timeout_seconds: Timeout
    total_timeout_seconds: Timeout
    max_body_bytes: Limit
    max_connections: Limit
    crypto_concurrency: Limit
    scan_batch_size: Limit
    lease_seconds: Limit
    query_backoff_minutes: tuple[Limit, ...]
    notice_backoff_minutes: tuple[Limit, ...]

    @field_validator("callback_origin", mode="before")
    @classmethod
    def check_origin(cls, value: str | None) -> str | None:
        # 未配置真实商户时没有公网回调，必须显式提供 null。
        if value is None or value == "null":
            return None
        if not isinstance(value, str):
            raise ValueError("pay.callback_origin")
        parts = urlsplit(value)
        if (
            not parts.hostname
            or value != f"https://{parts.hostname}"
            or not parts.hostname.isascii()
            or any(
                not label
                or label.startswith("-")
                or label.endswith("-")
                or len(label) > 63
                or not label.replace("-", "").isalnum()
                for label in parts.hostname.split(".")
            )
        ):
            raise ValueError("pay.callback_origin")
        return value

    @model_validator(mode="after")
    def validate_settings(self) -> Self:
        if self.query_backoff_minutes != (1, 3, 5, 10, 30) or self.notice_backoff_minutes != (
            1,
            5,
            15,
            60,
            360,
        ):
            raise ValueError("pay.backoff_minutes")
        if self.lease_seconds <= self.total_timeout_seconds:
            raise ValueError("pay.lease_seconds")
        if self.mode not in ("dev", "test") and self.mock_enabled:
            raise ValueError("pay.mock_enabled")
        if (
            self.mode == "prod"
            and self.callback_origin is not None
            and "sandbox" in self.callback_origin
        ):
            raise ValueError("pay.callback_origin")
        refs = set()
        identities = {}
        for item in self.credentials:
            if item.mode != self.mode or item.credential_ref.casefold() in refs:
                raise ValueError("pay.credentials.credential_ref")
            refs.add(item.credential_ref.casefold())
            identity = (item.merchant_no, item.gateway_app_id)
            if item.product in identities and identities[item.product] != identity:
                raise ValueError("pay.credentials.identity")
            identities[item.product] = identity
            if self.mode == "prod" and any(
                tag in value.lower()
                for value in (*identity, item.credential_ref)
                for tag in ("mock", "sandbox")
            ):
                raise ValueError("pay.credentials.environment")
            if isinstance(item, MockSettings):
                if not self.mock_enabled:
                    raise ValueError("pay.credentials.mock")
            elif self.callback_origin is None:
                raise ValueError("pay.callback_origin")
            if isinstance(item, AlipaySettings) and item.sandbox and self.mode == "prod":
                raise ValueError("pay.credentials.sandbox")
        if self.mock_enabled and "MOCK" not in identities:
            raise ValueError("pay.credentials.mock")
        return self

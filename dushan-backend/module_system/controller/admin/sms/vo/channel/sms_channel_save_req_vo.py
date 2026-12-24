from typing import Annotated

from pydantic import Field, ValidationInfo, field_validator

from framework.common.contracts import (
    SnowflakeIdInput,
)
from framework.common.schemas import BaseRequestVO
from framework.common.validator import URL, InEnum, NotEmpty, NotNull, validate_field
from module_system.framework.sms.enums.sms_channel_enum import SmsChannelEnum


class SmsChannelSaveReqVO(BaseRequestVO):
    """管理后台 - 短信渠道创建/修改 Request VO"""

    id: Annotated[SnowflakeIdInput | None, Field(None, description="编号")]
    signature: Annotated[str, Field(..., min_length=1, max_length=12, description="短信签名")]
    code: Annotated[str, Field(..., description="渠道编码，参见 SmsChannelEnum 枚举类")]
    status: Annotated[int, Field(..., description="启用状态")]
    remark: Annotated[str | None, Field(None, description="备注")]
    api_key: Annotated[str | None, Field(None, description="短信 API 的账号；更新省略时保留原值")]
    api_secret: Annotated[
        str | None, Field(None, description="短信 API 的密钥；更新省略时保留原值")
    ]
    callback_url: Annotated[str | None, Field(None, description="短信发送回调 URL")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "id": "1024",
                    "signature": "渡山源码",
                    "code": "ALIYUN",
                    "status": 1,
                    "remark": "fastapi 是最好用的 web 框架",
                    "apiKey": "dushan",
                    "apiSecret": "secret",
                    "callbackUrl": "http://www.dushan.info",
                }
            ]
        }
    }

    @field_validator("signature", mode="before")
    @classmethod
    def _validate_signature(cls, v: str) -> str:
        validate_field(
            "validation.system.sms_signature_required",
            NotNull.require_not_null,
            field_name="signature",
            value=v,
            error_msg="短信签名不能为空",
        )
        return v

    @field_validator("code", mode="before")
    @classmethod
    def _validate_code(cls, v: str) -> str:
        validate_field(
            "validation.system.sms_channel_code_invalid",
            InEnum.require_in_enum,
            field_name="code",
            value=v,
            enum_class=SmsChannelEnum,
            error_msg="渠道编码必须在指定范围 {value}",
        )
        return v

    @field_validator("status", mode="before")
    @classmethod
    def _validate_status(cls, v: int) -> int:
        validate_field(
            "validation.system.sms_channel_status_required",
            NotNull.require_not_null,
            field_name="status",
            value=v,
            error_msg="启用状态不能为空",
        )
        return v

    @field_validator("api_key", mode="before")
    @classmethod
    def _validate_api_key(cls, v: str | None, info: ValidationInfo) -> str | None:
        if info.data.get("id") is None or v is not None:
            validate_field(
                "validation.system.sms_api_account_required",
                NotEmpty.require_not_empty,
                field_name="api_key",
                value=v,
                error_msg="短信 API 的账号不能为空",
            )
        return v

    @field_validator("api_secret", mode="before")
    @classmethod
    def _validate_api_secret(cls, v: str | None, info: ValidationInfo) -> str | None:
        if info.data.get("id") is None or v is not None:
            validate_field(
                "validation.system.sms_api_secret_required",
                NotEmpty.require_not_empty,
                field_name="api_secret",
                value=v,
                error_msg="短信 API 的密钥不能为空",
            )
        return v

    @field_validator("callback_url", mode="before")
    @classmethod
    def _validate_callback_url(cls, v: str | None) -> str | None:
        if v is not None and v.strip() != "":
            validate_field(
                "validation.system.callback_url_invalid",
                URL.require_url,
                field_name="callback_url",
                value=v,
                error_msg="回调 URL 格式不正确",
            )
        return v

from typing import Annotated, Any

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO
from framework.common.validator import AssertTrue, InEnum, Mobile, NotEmpty, validate_field
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum


class AppAuthSmsLoginReqVO(BaseRequestVO):
    """用户 App - 手机短信验证码登录 Request VO，支持登录时附带绑定社交账号。"""

    mobile: Annotated[str, Field(..., description="手机号码")]
    code: Annotated[str, Field(..., description="手机短信验证码")]
    social_type: Annotated[
        int | None, Field(None, description="社交平台类型，参见 SocialTypeEnum 枚举值")
    ]
    social_code: Annotated[str | None, Field(None, description="社交授权码")]
    social_state: Annotated[str | None, Field(None, description="社交授权 state")]
    client_id: str | None = None
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "mobile": "13312341234",
                    "code": "1234",
                }
            ]
        }
    }

    @field_validator("mobile", mode="before")
    @classmethod
    def _validate_mobile(cls, v: Any) -> Any:
        validate_field(
            "validation.member.mobile_required",
            NotEmpty.require_not_empty,
            field_name="mobile",
            value=v,
            error_msg="手机号不能为空",
        )
        validate_field(
            "validation.member.invalid_mobile",
            Mobile.require_mobile,
            field_name="mobile",
            value=v,
            error_msg="手机号格式不正确",
        )
        return v

    @field_validator("code", mode="before")
    @classmethod
    def _validate_code(cls, v: Any) -> Any:
        validate_field(
            "validation.member.sms_code_required",
            NotEmpty.require_not_empty,
            field_name="code",
            value=v,
            error_msg="手机短信验证码不能为空",
        )
        return v

    @field_validator("social_type", mode="before")
    @classmethod
    def _validate_social_type(cls, v: Any) -> Any:
        if v is not None:
            validate_field(
                "validation.member.invalid_social_type",
                InEnum.require_in_enum,
                field_name="social_type",
                value=v,
                enum_class=SocialTypeEnum,
                error_msg="社交平台类型不正确",
            )
        return v

    @field_validator("social_code", mode="before")
    @classmethod
    def _validate_social_code(cls, v: Any) -> Any:
        if v is not None:
            validate_field(
                "validation.member.authorization_code_required",
                AssertTrue.require_true,
                field_name="social_code",
                value=bool(v),
                error_msg="授权码不能为空",
            )
        return v

    @field_validator("social_state", mode="before")
    @classmethod
    def _validate_social_state(cls, v: Any) -> Any:
        if v is not None:
            validate_field(
                "validation.member.authorization_state_required",
                AssertTrue.require_true,
                field_name="social_state",
                value=bool(v),
                error_msg="授权 state 不能为空",
            )
        return v

    @field_validator("client_id", mode="before")
    @classmethod
    def _validate_client_id(cls, v: Any) -> Any:
        if v is None:
            return v
        validate_field(
            "validation.member.client_required",
            NotEmpty.require_not_empty,
            field_name="client_id",
            value=v,
            error_msg="客户端ID不能为空",
        )
        return v

    @model_validator(mode="after")
    def _validate_social_binding_pair(self) -> "AppAuthSmsLoginReqVO":
        if self.social_type is not None and (not self.social_code or not self.social_state):
            raise PydanticCustomError(
                "validation.member.social_binding_pair", "绑定社交账号时必须同时提供授权码与 state"
            )
        return self

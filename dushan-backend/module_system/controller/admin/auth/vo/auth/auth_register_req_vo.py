from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.validator import NotEmpty, NotNull, Pattern, Size, validate_field
from framework.starter_security.public import PasswordEncoder
from module_system.controller.admin.auth.vo.auth.captcha_verification_req_vo import (
    CaptchaVerificationReqVO,
)


class AuthRegisterReqVO(CaptchaVerificationReqVO):
    """管理后台 - 注册 Request VO"""

    username: Annotated[str, Field(..., description="用户账号")]
    nickname: Annotated[str, Field(..., description="用户昵称")]
    password: Annotated[str, Field(..., description="密码")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "username": "lele",
                    "nickname": "乐乐",
                    "password": "dushan123",
                    "captchaVerification": "PfcH6mgr8tpXuMWFjvW6YVaqrswIuwmWI5dsVZSg7sGpWtDCUbHuDEXl3cFB1+VvCC/rAkSwK8Fad52FSuncVg==",
                }
            ]
        }
    }

    @field_validator("username", mode="before")
    @classmethod
    def _validate_username(cls, v: Any) -> Any:
        validate_field(
            "validation.system.username_required",
            NotNull.require_not_null,
            field_name="username",
            value=v,
            error_msg="用户账号不能为空",
        )
        validate_field(
            "validation.system.registration_username_format",
            Pattern.require_pattern,
            field_name="username",
            value=v,
            pattern="^[a-zA-Z0-9]{4,30}$",
            error_msg="用户账号由数字、字母组成",
        )
        validate_field(
            "validation.system.registration_username_length",
            Size.require_size,
            field_name="username",
            value=v,
            min_length=4,
            max_length=30,
            error_msg="用户账号长度为4-30个字符",
        )
        return v

    @field_validator("nickname", mode="before")
    @classmethod
    def _validate_nickname(cls, v: Any) -> Any:
        validate_field(
            "validation.system.nickname_required",
            NotNull.require_not_null,
            field_name="nickname",
            value=v,
            error_msg="用户昵称不能为空",
        )
        validate_field(
            "validation.system.nickname_length",
            Size.require_size,
            field_name="nickname",
            value=v,
            min_length=0,
            max_length=30,
            error_msg="用户昵称长度不能超过30个字符",
        )
        return v

    @field_validator("password")
    @classmethod
    def _validate_password(cls, v: Any) -> Any:
        validate_field(
            "validation.system.password_required",
            NotEmpty.require_not_empty,
            field_name="password",
            value=v,
            error_msg="密码不能为空",
        )
        if not 1 <= len(v.encode("utf-8")) <= PasswordEncoder.MAX_BYTES:
            raise PydanticCustomError(
                "validation.system.password_bytes",
                f"密码必须为 1 到 {PasswordEncoder.MAX_BYTES} 个 UTF-8 字节",
                {"args": (PasswordEncoder.MAX_BYTES,)},
            )
        return v

from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO
from framework.common.validator import Length, Mobile, NotEmpty, Pattern, validate_field
from framework.starter_security.public import PasswordEncoder


class AppMemberUserResetPasswordReqVO(BaseRequestVO):
    """用户 App - 重置密码 Request VO。"""

    mobile: Annotated[str, Field(..., description="手机号码")]
    password: Annotated[str, Field(..., description="新密码")]
    code: Annotated[str, Field(..., description="手机验证码")]

    @field_validator("mobile", mode="before")
    @classmethod
    def _validate_mobile(cls, v: Any) -> Any:
        validate_field(
            "validation.member.mobile_required",
            NotEmpty.require_not_empty,
            "mobile",
            v,
            "手机号不能为空",
        )
        return validate_field(
            "validation.member.invalid_mobile",
            Mobile.require_mobile,
            "mobile",
            v,
            "手机号格式不正确",
        )

    @field_validator("password")
    @classmethod
    def _validate_password(cls, v: str) -> str:
        validate_field(
            "validation.member.new_password_required",
            NotEmpty.require_not_empty,
            "password",
            v,
            "新密码不能为空",
        )
        if not 1 <= len(v.encode("utf-8")) <= PasswordEncoder.MAX_BYTES:
            raise PydanticCustomError(
                "validation.member.password_length",
                f"密码必须为 1 到 {PasswordEncoder.MAX_BYTES} 个 UTF-8 字节",
            )
        return v

    @field_validator("code", mode="before")
    @classmethod
    def _validate_code(cls, v: Any) -> Any:
        validate_field(
            "validation.member.code_required",
            NotEmpty.require_not_empty,
            "code",
            v,
            "手机验证码不能为空",
        )
        validate_field(
            "validation.member.code_length",
            Length.require_length,
            "code",
            v,
            min_length=4,
            max_length=6,
            error_msg="手机验证码长度为 4-6 位",
        )
        return validate_field(
            "validation.member.code_digits",
            Pattern.require_pattern,
            "code",
            v,
            r"^[0-9]+$",
            "手机验证码必须都是数字",
        )

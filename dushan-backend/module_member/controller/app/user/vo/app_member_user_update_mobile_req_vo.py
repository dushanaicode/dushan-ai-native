from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.schemas import BaseRequestVO
from framework.common.validator import Length, Mobile, NotEmpty, Pattern, validate_field


class AppMemberUserUpdateMobileReqVO(BaseRequestVO):
    """用户 App - 修改手机号码 Request VO。"""

    code: Annotated[str, Field(..., description="新手机验证码")]
    mobile: Annotated[str, Field(..., description="新手机号码")]
    old_code: Annotated[str | None, Field(default=None, description="原手机验证码")]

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

    @field_validator("old_code", mode="before")
    @classmethod
    def _validate_old_code(cls, v: Any) -> Any:
        if v is None:
            return None
        validate_field(
            "validation.member.old_code_length",
            Length.require_length,
            "old_code",
            v,
            min_length=4,
            max_length=6,
            error_msg="原手机验证码长度为 4-6 位",
        )
        return validate_field(
            "validation.member.old_code_digits",
            Pattern.require_pattern,
            "old_code",
            v,
            r"^[0-9]+$",
            "原手机验证码必须都是数字",
        )

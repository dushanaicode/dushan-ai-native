from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.validator import NotEmpty, validate_field
from framework.starter_security.public import PasswordEncoder
from module_system.controller.admin.auth.vo.auth.auth_recovery_contact_req_vo import (
    AuthRecoveryContactReqVO,
)


class AuthResetPasswordReqVO(AuthRecoveryContactReqVO):
    """管理后台 - 通过已绑定的手机号或邮箱重置密码。"""

    password: Annotated[str, Field(..., description="密码")]
    code: Annotated[str, Field(..., description="收到的验证码", pattern=r"^\d{4,6}$")]
    model_config = {
        "json_schema_extra": {
            "examples": [{"password": "dushan123", "mobile": "13312341234", "code": "123456"}]
        }
    }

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

    @field_validator("code", mode="before")
    @classmethod
    def _validate_code(cls, v: Any) -> Any:
        validate_field(
            "validation.system.verification_code_required",
            NotEmpty.require_not_empty,
            field_name="code",
            value=v,
            error_msg="验证码不能为空",
        )
        return v

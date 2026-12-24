from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO
from framework.common.validator import NotEmpty, validate_field
from framework.starter_security.public import PasswordEncoder


class UserProfileUpdatePasswordReqVO(BaseRequestVO):
    """管理后台 - 用户个人中心更新密码 Request VO"""

    old_password: Annotated[str, Field(..., description="旧密码")]
    new_password: Annotated[str, Field(..., description="新密码")]
    model_config = {
        "json_schema_extra": {"examples": [{"oldPassword": "123456", "newPassword": "654321"}]}
    }

    @field_validator("old_password")
    @classmethod
    def _validate_old_password_not_empty_size(cls, v: Any) -> Any:
        validate_field(
            "validation.system.old_password_required",
            NotEmpty.require_not_empty,
            field_name="old_password",
            value=v,
            error_msg="旧密码不能为空",
        )
        if not 1 <= len(v.encode("utf-8")) <= PasswordEncoder.MAX_BYTES:
            raise PydanticCustomError(
                "validation.system.password_bytes",
                f"密码必须为 1 到 {PasswordEncoder.MAX_BYTES} 个 UTF-8 字节",
                {"args": (PasswordEncoder.MAX_BYTES,)},
            )
        return v

    @field_validator("new_password")
    @classmethod
    def _validate_new_password_not_empty_size(cls, v: Any) -> Any:
        validate_field(
            "validation.system.new_password_required",
            NotEmpty.require_not_empty,
            field_name="new_password",
            value=v,
            error_msg="新密码不能为空",
        )
        if not 1 <= len(v.encode("utf-8")) <= PasswordEncoder.MAX_BYTES:
            raise PydanticCustomError(
                "validation.system.password_bytes",
                f"密码必须为 1 到 {PasswordEncoder.MAX_BYTES} 个 UTF-8 字节",
                {"args": (PasswordEncoder.MAX_BYTES,)},
            )
        return v

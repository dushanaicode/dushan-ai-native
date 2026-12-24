from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import (
    SnowflakeIdInput,
)
from framework.common.schemas import BaseRequestVO
from framework.common.validator import NotEmpty, NotNull, validate_field
from framework.starter_security.public import PasswordEncoder


class UserUpdatePasswordReqVO(BaseRequestVO):
    """管理后台 - 用户密码更新 Request VO"""

    id: Annotated[SnowflakeIdInput, Field(..., description="用户编号")]
    password: Annotated[str, Field(..., description="密码")]
    model_config = {"json_schema_extra": {"examples": [{"id": "1024", "password": "123456"}]}}

    @field_validator("id", mode="before")
    @classmethod
    def _validate_id_not_null(cls, v: Any) -> Any:
        validate_field(
            "validation.system.user_id_required",
            NotNull.require_not_null,
            field_name="id",
            value=v,
            error_msg="用户编号不能为空",
        )
        return v

    @field_validator("password")
    @classmethod
    def _validate_password_not_empty_length(cls, v: Any) -> Any:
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

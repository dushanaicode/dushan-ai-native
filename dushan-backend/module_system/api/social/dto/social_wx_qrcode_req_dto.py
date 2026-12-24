from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.enums import UserTypeEnum
from framework.common.schemas import BaseDTO
from framework.common.validator import InEnum, NotEmpty


class SocialWxQrcodeReqDTO(BaseDTO):
    """获取小程序码 Request DTO"""

    user_type: Annotated[int, Field(..., description="用户类型")]
    scene: Annotated[str, Field(..., description="场景")]
    path: Annotated[str, Field(..., description="页面路径")]
    width: Annotated[int, Field(default=430, ge=280, le=1280, description="二维码宽度")]
    auto_color: Annotated[bool, Field(default=False, description="是否自动配置线条颜色")]
    check_path: Annotated[bool, Field(default=True, description="是否检查 page 是否存在")]
    hyaline: Annotated[bool, Field(default=False, description="是否需要透明底色")]

    @field_validator("user_type", mode="before")
    @classmethod
    def _validate_user_type(cls, v: Any) -> int:
        if type(v) is not int:
            raise ValueError("用户类型必须为整数")
        InEnum.require_in_enum(
            field_name="user_type",
            value=v,
            enum_class=UserTypeEnum,
            error_msg="用户类型无效",
        )
        return v

    @field_validator("scene", mode="before")
    @classmethod
    def _validate_scene(cls, v: Any) -> str:
        NotEmpty.require_not_empty(field_name="scene", value=v, error_msg="场景不能为空")
        if not isinstance(v, str) or not v.strip():
            raise ValueError("场景不能为空")
        return v

    @field_validator("path", mode="before")
    @classmethod
    def _validate_path(cls, v: Any) -> str:
        NotEmpty.require_not_empty(field_name="path", value=v, error_msg="页面路径不能为空")
        if not isinstance(v, str) or not v.strip():
            raise ValueError("页面路径不能为空")
        return v

    @field_validator("width", mode="before")
    @classmethod
    def _validate_width(cls, v: Any) -> int:
        if type(v) is not int:
            raise ValueError("二维码宽度必须为整数")
        return v

    @field_validator("auto_color", "check_path", "hyaline", mode="before")
    @classmethod
    def _validate_bool_flags(cls, v: Any) -> bool:
        if type(v) is not bool:
            raise ValueError("开关参数必须为布尔值")
        return v

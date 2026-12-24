from typing import Annotated, Any

from pydantic import Field, HttpUrl, TypeAdapter, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import (
    SnowflakeIdInput,
)
from framework.common.schemas import BaseRequestVO
from framework.common.validator import Email, Mobile, NotEmpty, Pattern, Size, validate_field
from framework.starter_security.public import DiffField

ADMIN_AVATAR_MAX_LENGTH = 512
_ADMIN_AVATAR_URL_ADAPTER = TypeAdapter(HttpUrl)


def validate_admin_avatar_url(value: Any) -> str | None:
    """统一校验管理员头像的 HTTP/HTTPS 地址格式及 512 字符存储上限。"""
    if value is None:
        return None
    if not isinstance(value, str):
        raise PydanticCustomError(
            "validation.system.avatar_invalid", "用户头像必须是有效的 HTTP/HTTPS 地址"
        )
    if len(value) > ADMIN_AVATAR_MAX_LENGTH:
        raise PydanticCustomError(
            "validation.system.avatar_length",
            f"用户头像地址长度不能超过 {ADMIN_AVATAR_MAX_LENGTH} 个字符",
            {"args": (ADMIN_AVATAR_MAX_LENGTH,)},
        )
    parsed = _ADMIN_AVATAR_URL_ADAPTER.validate_python(value)
    normalized = str(parsed)
    if len(normalized) > ADMIN_AVATAR_MAX_LENGTH:
        raise PydanticCustomError(
            "validation.system.avatar_length",
            f"用户头像地址长度不能超过 {ADMIN_AVATAR_MAX_LENGTH} 个字符",
            {"args": (ADMIN_AVATAR_MAX_LENGTH,)},
        )
    return normalized


class UserBaseReqVO(BaseRequestVO):
    """管理后台 - 用户请求公共字段基类"""

    username: Annotated[str, DiffField(name="用户账号"), Field(..., description="用户账号")]
    nickname: Annotated[str, DiffField(name="用户昵称"), Field(..., description="用户昵称")]
    remark: Annotated[str | None, DiffField(name="备注"), Field(default=None, description="备注")]
    dept_id: Annotated[
        SnowflakeIdInput | None,
        DiffField(name="部门", formatter="get_dept_by_id"),
        Field(default=None, description="部门编号"),
    ]
    post_ids: Annotated[
        list[SnowflakeIdInput] | None,
        DiffField(name="岗位", formatter="get_post_by_id"),
        Field(default=None, description="岗位编号"),
    ]
    email: Annotated[
        str | None,
        DiffField(name="用户邮箱", formatter="_MASK"),
        Field(default=None, description="用户邮箱"),
    ]
    mobile: Annotated[
        str | None,
        DiffField(name="手机号码", formatter="_MASK"),
        Field(default=None, description="手机号码"),
    ]
    sex: Annotated[
        int | None,
        DiffField(name="用户性别", formatter="get_sex"),
        Field(default=None, description="用户性别，参见 CommonSexEnum 枚举类"),
    ]
    avatar: Annotated[
        str | None, DiffField(name="用户头像"), Field(default=None, description="用户头像")
    ]

    @field_validator("username", mode="before")
    @classmethod
    def _validate_username_not_empty_pattern_size(cls, v: Any) -> Any:
        validate_field(
            "validation.system.username_required",
            NotEmpty.require_not_empty,
            field_name="username",
            value=v,
            error_msg="用户账号不能为空",
        )
        validate_field(
            "validation.system.username_format",
            Pattern.require_pattern,
            field_name="username",
            value=v,
            pattern="^[a-zA-Z0-9]+$",
            error_msg="用户账号由 数字、字母 组成",
        )
        validate_field(
            "validation.system.username_length",
            Size.require_size,
            field_name="username",
            value=v,
            min_length=4,
            max_length=30,
            error_msg="用户账号长度为 4-30 个字符",
        )
        return v

    @field_validator("nickname", mode="before")
    @classmethod
    def _validate_nickname_max_size(cls, v: str | None) -> str | None:
        if v is not None:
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

    @field_validator("email", mode="before")
    @classmethod
    def _validate_email_format_max_size(cls, v: str | None) -> str | None:
        if v is not None:
            validate_field(
                "validation.system.email_invalid",
                Email.require_email,
                field_name="email",
                value=v,
                error_msg="邮箱格式不正确",
            )
            validate_field(
                "validation.system.email_length",
                Size.require_size,
                field_name="email",
                value=v,
                min_length=0,
                max_length=50,
                error_msg="邮箱长度不能超过 50 个字符",
            )
        return v

    @field_validator("mobile", mode="before")
    @classmethod
    def _validate_mobile_format(cls, v: str | None) -> str | None:
        if v is not None:
            validate_field(
                "validation.system.mobile_invalid",
                Mobile.require_mobile,
                field_name="mobile",
                value=v,
                error_msg="手机号格式不正确",
            )
        return v

    @field_validator("avatar", mode="before")
    @classmethod
    def _validate_avatar_url(cls, v: Any) -> str | None:
        return validate_admin_avatar_url(v)

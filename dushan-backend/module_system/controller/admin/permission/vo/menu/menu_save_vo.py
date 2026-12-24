from typing import Annotated, Literal

from pydantic import Field, ValidationInfo, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import (
    SnowflakeIdInput,
    SnowflakeReferenceInput,
)
from framework.common.schemas import BaseRequestVO
from framework.common.validator import URL, NotBlank, NotEmpty, NotNull, Size, validate_field


class MenuSaveVO(BaseRequestVO):
    """管理后台 - 菜单创建/修改 Request VO"""

    id: Annotated[SnowflakeIdInput | None, Field(None, description="菜单编号")]
    name: Annotated[str, Field(..., description="菜单名称")]
    permission: Annotated[
        str | None, Field(None, description="权限标识，仅菜单类型为按钮时，才需要传递")
    ]
    kind: Literal["group", "page", "action", "link", "iframe"]
    sort: Annotated[int, Field(..., description="显示顺序")]
    parent_id: Annotated[SnowflakeReferenceInput, Field(..., description="父菜单 ID")]
    path: Annotated[
        str | None,
        Field(
            None,
            description="路由地址，菜单类型为目录、页面、外链或内嵌时必填",
            validate_default=True,
        ),
    ]
    icon: Annotated[
        str | None, Field(None, description="菜单图标，仅菜单类型为菜单或者目录时，才需要传")
    ]
    component: Annotated[
        str | None, Field(None, description="组件路径，仅菜单类型为菜单时，才需要传")
    ]
    component_name: Annotated[str | None, Field(None, description="组件名")]
    status: Annotated[int, Field(..., description="状态，见 StatusEnum 枚举")]
    visible: Annotated[bool, Field(True, description="是否可见")]
    keep_alive: Annotated[bool, Field(True, description="是否缓存")]
    always_show: Annotated[bool, Field(True, description="是否总是显示")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "id": "1024",
                    "name": "渡山",
                    "permission": "sys:menu:add",
                    "sort": 1024,
                    "parentId": "1024",
                    "path": "post",
                    "icon": "/menu/list",
                    "component": "system/post/index",
                    "componentName": "SystemUser",
                    "status": 1,
                    "visible": False,
                    "keepAlive": False,
                    "alwaysShow": False,
                    "kind": "page",
                }
            ]
        }
    }

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, v: str) -> str:
        validate_field(
            "validation.system.menu_name_required",
            NotEmpty.require_not_empty,
            field_name="name",
            value=v,
            error_msg="菜单名称不能为空",
        )
        validate_field(
            "validation.system.menu_name_length",
            Size.require_size,
            field_name="name",
            value=v,
            min_length=0,
            max_length=50,
            error_msg="菜单名称长度不能超过50个字符",
        )
        return v

    @field_validator("permission", mode="before")
    @classmethod
    def _validate_permission(cls, v: str | None) -> str | None:
        if v:
            validate_field(
                "validation.system.permission_length",
                Size.require_size,
                field_name="permission",
                value=v,
                min_length=0,
                max_length=100,
                error_msg="权限标识长度不能超过100个字符",
            )
        return v

    @field_validator("kind", mode="before")
    @classmethod
    def _validate_kind(cls, v: int) -> int:
        validate_field(
            "validation.system.menu_type_required",
            NotNull.require_not_null,
            field_name="kind",
            value=v,
            error_msg="菜单类型不能为空",
        )
        return v

    @field_validator("sort", mode="before")
    @classmethod
    def _validate_sort(cls, v: int) -> int:
        validate_field(
            "validation.system.sort_required",
            NotNull.require_not_null,
            field_name="sort",
            value=v,
            error_msg="显示顺序不能为空",
        )
        return v

    @field_validator("parent_id", mode="before")
    @classmethod
    def _validate_parent_id(cls, v: int) -> int:
        validate_field(
            "validation.system.parent_menu_required",
            NotNull.require_not_null,
            field_name="parent_id",
            value=v,
            error_msg="父菜单 ID 不能为空",
        )
        return v

    @field_validator("path", mode="before")
    @classmethod
    def _validate_path(cls, v: str | None) -> str | None:
        if v:
            validate_field(
                "validation.system.route_length",
                Size.require_size,
                field_name="path",
                value=v,
                min_length=0,
                max_length=200,
                error_msg="路由地址不能超过200个字符",
            )
        return v

    @field_validator("path", mode="after")
    @classmethod
    def _validate_path_by_kind(cls, v: str | None, info: ValidationInfo) -> str | None:
        if info.data.get("kind") in ("group", "page", "link", "iframe"):
            validate_field(
                "validation.system.route_required",
                NotBlank.require_not_blank,
                field_name="path",
                value=v,
                error_msg="路由地址不能为空",
            )
            if any(ch in v for ch in ("?", "#", "\\")) or v.startswith("//"):
                raise PydanticCustomError(
                    "validation.system.route_invalid", "路由地址不能包含 ?、#、\\ 或以 // 开头"
                )
        return v

    @field_validator("component", mode="before")
    @classmethod
    def _validate_component(cls, v: str | None) -> str | None:
        if v:
            validate_field(
                "validation.system.component_length",
                Size.require_size,
                field_name="component",
                value=v,
                min_length=0,
                max_length=200,
                error_msg="组件路径不能超过200个字符",
            )
        return v

    @field_validator("status", mode="before")
    @classmethod
    def _validate_status(cls, v: int) -> int:
        validate_field(
            "validation.system.status_required",
            NotNull.require_not_null,
            field_name="status",
            value=v,
            error_msg="状态不能为空",
        )
        return v

    url: Annotated[
        str | None,
        Field(None, description="外部地址，仅菜单类型为外链或内嵌时必填", validate_default=True),
    ]
    data_permission: bool = False

    @field_validator("url", mode="after")
    @classmethod
    def _validate_url_by_kind(cls, v: str | None, info: ValidationInfo) -> str | None:
        if info.data.get("kind") in ("link", "iframe"):
            validate_field(
                "validation.system.external_url_required",
                NotBlank.require_not_blank,
                field_name="url",
                value=v,
                error_msg="外部地址不能为空",
            )
            validate_field(
                "validation.system.external_url_length",
                Size.require_size,
                field_name="url",
                value=v,
                min_length=0,
                max_length=2048,
                error_msg="外部地址长度不能超过2048个字符",
            )
            validate_field(
                "validation.system.external_url_invalid",
                URL.require_url,
                field_name="url",
                value=v,
                error_msg="外部地址必须是合法的 http/https 地址",
            )
        return v

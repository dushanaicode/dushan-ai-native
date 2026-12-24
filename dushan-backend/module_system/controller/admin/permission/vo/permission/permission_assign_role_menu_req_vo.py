from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import (
    SnowflakeIdInput,
)
from framework.common.schemas import BaseRequestVO
from framework.common.validator import NotNull, validate_field


class PermissionAssignRoleMenuReqVO(BaseRequestVO):
    """管理后台 - 分配角色菜单 Request VO"""

    role_id: Annotated[SnowflakeIdInput, Field(..., description="角色编号")]
    menu_ids: Annotated[set[SnowflakeIdInput], Field(..., description="菜单编号列表")]
    authorization_revision: Annotated[int, Field(..., ge=0, description="授权基线版本")]
    model_config = {
        "json_schema_extra": {
            "examples": [{"roleId": "1", "menuIds": ["1", "3", "5"], "authorizationRevision": 1}]
        }
    }

    @field_validator("role_id", mode="before")
    @classmethod
    def _validate_role_id(cls, v: Any) -> Any:
        validate_field(
            "validation.system.role_id_required",
            NotNull.require_not_null,
            field_name="role_id",
            value=v,
            error_msg="角色编号不能为空",
        )
        return v

    @field_validator("menu_ids", mode="before")
    @classmethod
    def _validate_menu_ids(cls, v: Any) -> Any:
        validate_field(
            "validation.system.menu_ids_required",
            NotNull.require_not_null,
            field_name="menu_ids",
            value=v,
            error_msg="菜单编号列表不能为空",
        )
        if not isinstance(v, (list, set, frozenset, tuple)):
            raise PydanticCustomError(
                "validation.system.menu_ids_collection", "菜单编号列表必须是集合"
            )
        return v

    @field_validator("authorization_revision", mode="before")
    @classmethod
    def _validate_authorization_revision(cls, v: Any) -> Any:
        validate_field(
            "validation.system.authorization_revision_required",
            NotNull.require_not_null,
            field_name="authorization_revision",
            value=v,
            error_msg="授权基线版本不能为空",
        )
        if type(v) is not int or v < 0:
            raise PydanticCustomError(
                "validation.system.authorization_revision_invalid", "授权基线版本必须为非负整数"
            )
        return v

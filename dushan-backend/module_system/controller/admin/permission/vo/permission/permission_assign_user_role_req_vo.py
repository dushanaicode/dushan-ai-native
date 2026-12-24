from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import (
    SnowflakeIdInput,
)
from framework.common.schemas import BaseRequestVO
from framework.common.validator import NotNull, validate_field


class PermissionAssignUserRoleReqVO(BaseRequestVO):
    """管理后台 - 用户角色分配 Request VO"""

    user_id: Annotated[SnowflakeIdInput, Field(..., description="员工编号")]
    role_ids: Annotated[set[SnowflakeIdInput], Field(..., description="角色编号列表")]
    authorization_revision: Annotated[int, Field(..., ge=0, description="授权基线版本")]
    model_config = {
        "json_schema_extra": {
            "examples": [{"userId": "1", "roleIds": ["1", "3", "5"], "authorizationRevision": 1}]
        }
    }

    @field_validator("user_id", mode="before")
    @classmethod
    def _validate_user_id(cls, v: Any) -> Any:
        validate_field(
            "validation.system.user_id_required",
            NotNull.require_not_null,
            field_name="user_id",
            value=v,
            error_msg="用户编号不能为空",
        )
        return v

    @field_validator("role_ids", mode="before")
    @classmethod
    def _validate_role_ids(cls, v: Any) -> Any:
        validate_field(
            "validation.system.role_ids_required",
            NotNull.require_not_null,
            field_name="role_ids",
            value=v,
            error_msg="角色编号列表不能为空",
        )
        if not isinstance(v, (list, set, frozenset, tuple)):
            raise PydanticCustomError(
                "validation.system.role_ids_collection", "角色编号列表必须是集合"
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

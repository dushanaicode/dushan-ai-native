from typing import Annotated, Any, Self

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import (
    SnowflakeIdInput,
)
from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, NotEmpty, NotNull, validate_field
from framework.starter_data_permission.public import (
    DataScope,
)


class PermissionAssignRoleDataScopeReqVO(BaseRequestVO):
    """管理后台 - 分配角色数据权限 Request VO"""

    role_id: Annotated[SnowflakeIdInput, Field(..., title="角色编号", description="角色编号")]
    data_scope: Annotated[
        int, Field(..., title="数据范围", description="数据范围, 枚举值见 DataScope")
    ]
    data_scope_dept_ids: Annotated[
        set[SnowflakeIdInput] | None,
        Field(
            default=None,
            title="部门编号列表",
            description="部门编号列表，适用于DATA_SCOPE_DEPT_CUSTOM类型的数据权限",
        ),
    ]
    authorization_revision: Annotated[int, Field(..., ge=0, description="授权基线版本")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "roleId": "1",
                    "dataScope": 1,
                    "dataScopeDeptIds": ["10", "20", "30"],
                    "authorizationRevision": 1,
                }
            ]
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

    @field_validator("data_scope", mode="before")
    @classmethod
    def _validate_data_scope(cls, v: Any) -> Any:
        validate_field(
            "validation.system.scope_required",
            NotNull.require_not_null,
            field_name="data_scope",
            value=v,
            error_msg="数据范围不能为空",
        )
        validate_field(
            "validation.system.scope_invalid",
            InEnum.require_in_enum,
            field_name="data_scope",
            value=v,
            enum_class=DataScope,
            error_msg="数据范围必须是",
        )
        return v

    @field_validator("data_scope_dept_ids", mode="before")
    @classmethod
    def _validate_data_scope_dept_ids_collection(cls, v: Any) -> Any:
        if v is not None and not isinstance(v, (list, set, frozenset, tuple)):
            raise PydanticCustomError(
                "validation.system.departments_collection", "部门编号列表必须是集合"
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

    @model_validator(mode="after")
    def _validate_data_scope_dept_ids(self) -> Self:
        if DataScope.from_code(self.data_scope) is DataScope.DEPT_CUSTOM:
            validate_field(
                "validation.system.custom_departments_required",
                NotEmpty.require_not_empty,
                field_name="data_scope_dept_ids",
                value=self.data_scope_dept_ids,
                error_msg="部门编号列表不能为空，当数据范围为 DEPT_CUSTOM 时",
            )
        return self

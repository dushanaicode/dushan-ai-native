from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from sqlalchemy import Table, inspect
from sqlalchemy.orm import Mapper

from framework.starter_data_permission.definitions.constants.data_permission_error_codes import (
    DataPermissionErrorCodes,
)
from framework.starter_data_permission.exception.data_permission_exception import (
    DataPermissionException,
)
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_security.model.login_session import LoginSession


@dataclass(frozen=True, slots=True)
class DataPermissionModel:
    """每张受管表明确公开或受保护；列必须来自同一张受控表。"""

    target: type | Table
    public: bool
    user_column: str | None = None
    department_column: str | None = None
    resource: str | None = None
    user_type_column: str | None = None
    user_type_values: Mapping[str, int | str] | None = None
    table: Table = field(init=False, repr=False)
    model: type | None = field(init=False, repr=False)

    def __post_init__(self):
        if type(self.public) is not bool:
            raise ValueError("公开声明必须使用布尔值")
        if isinstance(self.target, Table):
            table, model = self.target, None
        else:
            mapper = inspect(self.target, raiseerr=False)
            if not isinstance(mapper, Mapper) or len(mapper.tables) != 1:
                raise ValueError("数据权限只接受明确的单表映射")
            table, model = mapper.local_table, self.target
        object.__setattr__(self, "table", table)
        object.__setattr__(self, "model", model)
        resource = table.key if self.resource is None else self.resource
        if not isinstance(resource, str) or not resource.strip() or resource != resource.strip():
            raise ValueError("数据权限资源标识不能为空或包含首尾空白")
        object.__setattr__(self, "resource", resource)
        if any(column.key.startswith("_dushan_dp_") for column in table.columns):
            raise ValueError("列名不能使用数据权限绑定参数的保留前缀")
        if not table.primary_key.columns:
            raise ValueError("受管数据模型必须声明主键")
        if not self.public and not (self.user_column or self.department_column):
            raise ValueError("受保护模型必须声明至少一类用户或部门归属列")
        if self.public and (
            self.user_column
            or self.department_column
            or self.user_type_column is not None
            or self.user_type_values is not None
        ):
            raise ValueError("公开模型不能同时声明记录范围")
        if (self.user_type_column is None) != (self.user_type_values is None):
            raise ValueError("主体类型列与认证域类型映射必须同时声明")
        if self.user_type_column is not None:
            if self.user_column is None:
                raise ValueError("声明主体类型过滤时必须同时声明用户归属列")
            if not isinstance(self.user_type_column, str) or not self.user_type_column:
                raise ValueError("主体类型列名不能为空")
        if len(set(self.authority_columns)) != len(self.authority_columns):
            raise ValueError("用户、部门和主体类型归属列不能复用")
        for name in self.authority_columns:
            if name not in table.c or table.c[name].type.python_type not in (int, str):
                raise ValueError("用户/部门/主体类型归属列必须为整数或字符串")
        if self.user_type_column is not None:
            if not isinstance(self.user_type_values, Mapping) or not self.user_type_values:
                raise ValueError("认证域主体类型映射必须为非空映射")
            expected_type = table.c[self.user_type_column].type.python_type
            normalized: dict[str, int | str] = {}
            for domain, value in self.user_type_values.items():
                if not isinstance(domain, str) or not domain or domain != domain.strip():
                    raise ValueError("主体类型映射的认证域标识不能为空或包含首尾空白")
                if type(value) is not expected_type:
                    raise ValueError("主体类型映射值必须与主体类型列类型一致")
                if isinstance(value, str) and (not value or value != value.strip()):
                    raise ValueError("字符串主体类型映射值不能为空或包含首尾空白")
                normalized[domain] = value
            object.__setattr__(self, "user_type_values", MappingProxyType(normalized))

    def subject_type_for(self, identity: object) -> int | str | None:
        """按已验证账号身份的认证域解析主体类型列目标值；非账号域或未映射域返回 None。"""
        if self.user_type_values is None:
            return None
        if not isinstance(identity, LoginSession) or identity.realm is not SecurityRealm.ACCOUNT:
            return None
        if identity.domain not in self.user_type_values:
            return None
        return self.user_type_values[identity.domain]

    def scope_values(self, column, values):
        """在已声明列的边界转换身份 ID，拒绝非规范或越界整数。"""
        if self.table.c[column].type.python_type is str:
            return values
        converted = set()
        for value in values:
            if not value.isascii() or not value.isdecimal():
                raise DataPermissionException(DataPermissionErrorCodes.PROVIDER)
            identifier = int(value)
            if str(identifier) != value or not 0 < identifier <= 2**63 - 1:
                raise DataPermissionException(DataPermissionErrorCodes.PROVIDER)
            converted.add(identifier)
        return frozenset(converted)

    @property
    def authority_columns(self):
        return tuple(
            name
            for name in (self.user_column, self.department_column, self.user_type_column)
            if name is not None
        )

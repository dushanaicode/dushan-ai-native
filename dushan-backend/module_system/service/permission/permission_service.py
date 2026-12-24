from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from framework.starter_data_permission.public import (
    DataScopeRule,
)
from framework.starter_security.public import (
    PermissionSnapshot,
)
from module_system.api.permission.dto.dept_data_permission_resp_dto import DeptDataPermissionRespDTO
from module_system.controller.admin.permission.vo.permission.permission_assign_role_data_scope_req_vo import (
    PermissionAssignRoleDataScopeReqVO,
)


@dataclass(frozen=True, slots=True)
class RoleMenuAssignment:
    """角色菜单真实存储关系及其读取基线版本。"""

    role_id: int
    menu_ids: frozenset[int]
    authorization_revision: int


@dataclass(frozen=True, slots=True)
class UserRoleAssignment:
    """用户角色真实存储关系及其读取基线版本。"""

    user_id: int
    role_ids: frozenset[int]
    authorization_revision: int


@runtime_checkable
class PermissionService(Protocol):
    async def has_any_permissions(self, user_id: int, *permissions: str) -> bool: ...

    async def has_any_permission(self, roles, permission: str) -> bool: ...

    async def has_any_roles(self, user_id: int, *roles: str) -> bool: ...

    async def require_user_writable(self, user_id: int) -> None: ...

    async def get_role_menu_assignment(self, role_id: int) -> RoleMenuAssignment: ...

    async def get_role_menu_list_by_role_id(self, role_id: int) -> set[int]: ...

    async def get_role_menu_list_by_role_ids(self, role_ids) -> set[int]: ...

    async def get_menu_role_id_list_by_menu_id_from_cache(self, menu_id: int) -> set[int]: ...

    async def assign_user_role(
        self, user_id: int, role_ids: set[int], authorization_revision: int
    ) -> None: ...

    async def get_user_role_assignment(self, user_id: int) -> UserRoleAssignment: ...

    async def get_user_role_id_list_by_user_id(self, user_id: int) -> set[int]: ...

    async def get_user_role_id_list_by_user_id_from_cache(self, user_id: int) -> set[int]: ...

    async def get_enable_user_role_list_by_user_id_from_cache(self, user_id: int): ...

    async def assign_role_data_scope(self, req: PermissionAssignRoleDataScopeReqVO) -> None: ...

    async def can_view_current_user(self, user_id: int) -> bool:
        """当前可见的指定员工是否也能看到当前员工。"""
        ...

    async def get_dept_data_permission(self, user_id: int) -> DeptDataPermissionRespDTO: ...

    async def assign_role_menu(
        self, role_id: int, menu_ids: set[int], authorization_revision: int
    ) -> None: ...

    async def process_menu_deleted(self, menu_id: int) -> None: ...

    async def process_role_deleted(self, role_id: int) -> None: ...

    async def process_user_deleted(self, user_id: int) -> None: ...

    async def get_user_role_id_list_by_role_id(self, role_ids) -> set[int]: ...

    async def get_user_menu_list_by_user_id_from_cache(self, user_id: int) -> set[int]: ...

    async def get_user_permission_codes(self, user_id: int) -> set[str]: ...

    async def authorization_revision(self, session) -> str: ...

    async def permission_snapshot(self, session, *, binding: str) -> PermissionSnapshot: ...

    async def data_rules(self, session) -> tuple[DataScopeRule, ...]: ...

    async def department_descendants(self, session, department_id: str) -> frozenset[str]: ...

    async def department_memberships(
        self, session, department_ids: frozenset[str]
    ) -> frozenset[str]: ...

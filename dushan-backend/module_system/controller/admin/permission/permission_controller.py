from fastapi import APIRouter, Body, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.starter_di.public import (
    DiDependency,
)
from framework.starter_security.public import (
    SecurityRealm,
)
from framework.starter_web.public import (
    Result,
    RoutePolicy,
)
from module_system.controller.admin.permission.vo.permission.permission_assign_role_data_scope_req_vo import (
    PermissionAssignRoleDataScopeReqVO,
)
from module_system.controller.admin.permission.vo.permission.permission_assign_role_menu_req_vo import (
    PermissionAssignRoleMenuReqVO,
)
from module_system.controller.admin.permission.vo.permission.permission_assign_user_role_req_vo import (
    PermissionAssignUserRoleReqVO,
)
from module_system.controller.admin.permission.vo.permission.permission_user_role_req_vo import (
    PermissionUserRoleReqVO,
)
from module_system.controller.admin.permission.vo.permission.role_ids_req_vo import RoleIdsReqVO
from module_system.controller.admin.permission.vo.permission.role_menu_assignment_resp_vo import (
    RoleMenuAssignmentRespVO,
)
from module_system.controller.admin.permission.vo.permission.role_menu_req_vo import (
    RoleMenuReqVO,
)
from module_system.controller.admin.permission.vo.permission.user_role_assignment_resp_vo import (
    UserRoleAssignmentRespVO,
)
from module_system.service.permission.permission_service import PermissionService

permission_controller = APIRouter(prefix="/permission", tags=["System - 权限管理"])


class PermissionController:
    @staticmethod
    @permission_controller.get("/list-role-menus", summary="获得角色拥有的菜单编号及授权基线版本")
    @RoutePolicy(
        permissions=("system:permission:assign-role-menu",),
        roles=("super_admin",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_role_menu_list(
        req_vo: RoleMenuReqVO = Query(),
        permission_service: PermissionService = Depends(DiDependency(PermissionService)),
    ) -> Result[RoleMenuAssignmentRespVO]:
        assignment = await permission_service.get_role_menu_assignment(req_vo.role_id)
        return Result.success(
            data=RoleMenuAssignmentRespVO(
                role_id=assignment.role_id,
                menu_ids=sorted(assignment.menu_ids),
                authorization_revision=assignment.authorization_revision,
            )
        )

    @staticmethod
    @permission_controller.get("/list-role-menus-by-ids", summary="获得多个角色拥有的菜单编号")
    @RoutePolicy(
        permissions=("system:permission:assign-role-menu",),
        roles=("super_admin",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_role_menu_list_by_ids(
        req_vo: RoleIdsReqVO = Query(),
        permission_service: PermissionService = Depends(DiDependency(PermissionService)),
    ) -> Result[set[SnowflakeIdStr]]:
        role_ids = req_vo.role_ids
        menu_ids = await permission_service.get_role_menu_list_by_role_ids(set(role_ids))
        return Result.success(data=menu_ids)

    @staticmethod
    @permission_controller.post("/assign-role-menu", summary="赋予角色菜单")
    @RoutePolicy(
        permissions=("system:permission:assign-role-menu",),
        roles=("super_admin",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def assign_role_menu(
        req_vo: PermissionAssignRoleMenuReqVO = Body(...),
        permission_service: PermissionService = Depends(DiDependency(PermissionService)),
    ) -> Result[bool]:
        await permission_service.assign_role_menu(
            req_vo.role_id, req_vo.menu_ids, req_vo.authorization_revision
        )
        return Result.success(data=True)

    @staticmethod
    @permission_controller.post("/assign-role-data-scope", summary="赋予角色数据权限")
    @RoutePolicy(
        permissions=("system:permission:assign-role-data-scope",),
        roles=("super_admin",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def assign_role_data_scope(
        req_vo: PermissionAssignRoleDataScopeReqVO = Body(...),
        permission_service: PermissionService = Depends(DiDependency(PermissionService)),
    ) -> Result[bool]:
        await permission_service.assign_role_data_scope(req_vo)
        return Result.success(data=True)

    @staticmethod
    @permission_controller.get(
        "/list-user-roles", summary="获得管理员拥有的角色编号列表及授权基线版本"
    )
    @RoutePolicy(
        permissions=("system:permission:assign-user-role",),
        roles=("super_admin",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def list_admin_roles(
        req_vo: PermissionUserRoleReqVO = Query(),
        permission_service: PermissionService = Depends(DiDependency(PermissionService)),
    ) -> Result[UserRoleAssignmentRespVO]:
        assignment = await permission_service.get_user_role_assignment(req_vo.user_id)
        return Result.success(
            data=UserRoleAssignmentRespVO(
                user_id=assignment.user_id,
                role_ids=sorted(assignment.role_ids),
                authorization_revision=assignment.authorization_revision,
            )
        )

    @staticmethod
    @permission_controller.post("/assign-user-role", summary="赋予用户角色")
    @RoutePolicy(
        permissions=("system:permission:assign-user-role",),
        roles=("super_admin",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def assign_user_role(
        req_vo: PermissionAssignUserRoleReqVO = Body(...),
        permission_service: PermissionService = Depends(DiDependency(PermissionService)),
    ) -> Result[bool]:
        await permission_service.assign_user_role(
            req_vo.user_id, req_vo.role_ids, req_vo.authorization_revision
        )
        return Result.success(data=True)

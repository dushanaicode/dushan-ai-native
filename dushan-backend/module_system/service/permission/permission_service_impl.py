from __future__ import annotations

from sqlalchemy import select

from framework.common.enums import StatusEnum
from framework.common.exception import (
    ConfigurationException,
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.starter_cache.public import cache
from framework.starter_data_permission.public import (
    DataPermissionErrorCodes,
    DataScope,
    DataScopeRule,
)
from framework.starter_database.public import (
    SessionProvider,
    transactional,
)
from framework.starter_di.public import (
    ApplicationContext,
    Inject,
    service,
)
from framework.starter_security.public import (
    PermissionSnapshot,
    SecurityContext,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
)
from module_system.api.permission.dto.dept_data_permission_resp_dto import DeptDataPermissionRespDTO
from module_system.api.permission.permission_api import MissingPeerDepartmentException
from module_system.controller.admin.permission.vo.permission.permission_assign_role_data_scope_req_vo import (
    PermissionAssignRoleDataScopeReqVO,
)
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.dal.dataobject.dept.dept_do import DeptDO
from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
from module_system.dal.dataobject.permission.authorization_revision_do import (
    AuthorizationRevisionDO,
)
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.dal.dataobject.permission.role_do import RoleDO
from module_system.dal.dataobject.permission.role_menu_do import RoleMenuDO
from module_system.dal.dataobject.permission.user_role_do import UserRoleDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.dal.mapper.auth.system_authentication_mapper import SystemAuthenticationMapper
from module_system.dal.mapper.dept.dept_mapper import DeptMapper
from module_system.dal.mapper.permission.menu_mapper import MenuMapper
from module_system.dal.mapper.permission.permission_user_role_mapper import PermissionUserRoleMapper
from module_system.dal.mapper.permission.role_mapper import RoleMapper
from module_system.dal.mapper.permission.role_menu_mapper import RoleMenuMapper
from module_system.dal.mapper.user.admin_user_mapper import AdminUserMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.permission.role_code_enum import (
    RoleCodeEnum,
)
from module_system.service.permission.authorization_revision_service import (
    AuthorizationRevisionService,
)
from module_system.service.permission.menu_hierarchy import (
    has_missing_parent,
    index_menus_by_id,
    resolve_effective_menus,
)
from module_system.service.permission.permission_cache_service import (
    PermissionCacheService,
)
from module_system.service.permission.permission_service import (
    PermissionService,
    RoleMenuAssignment,
    UserRoleAssignment,
)
from module_system.service.permission.system_access_policy_service import (
    SystemAccessPolicyService,
)
from module_system.spi.member.member_auth_subject_provider import MemberAuthSubjectProvider


@service(interface=PermissionService)
class PermissionServiceImpl(PermissionService):
    database: SessionProvider = Inject()
    role_menu_mapper: RoleMenuMapper = Inject()
    user_role_mapper: PermissionUserRoleMapper = Inject()
    roles: RoleMapper = Inject()
    menus: MenuMapper = Inject()
    users: AdminUserMapper = Inject()
    departments: DeptMapper = Inject()
    authentication: SystemAuthenticationMapper = Inject()
    revisions: AuthorizationRevisionService = Inject()
    events: PermissionCacheService = Inject()
    security: SecurityContext = Inject()
    access_policy: SystemAccessPolicyService = Inject()

    async def _roles(self, user_id):
        result = await self.roles.read_from_primary(
            select(RoleDO)
            .join(UserRoleDO, RoleDO.id == UserRoleDO.role_id)
            .where(UserRoleDO.user_id == user_id, RoleDO.status == StatusEnum.ENABLE.code)
        )
        roles = list(result.scalars().all())
        if not self.access_policy.is_owner(user_id):
            roles = [role for role in roles if not RoleCodeEnum.is_super_admin(role.code)]
        return roles

    def _super(self, roles):
        return self.access_policy.is_current_owner() and any(
            role.status == StatusEnum.ENABLE.code and RoleCodeEnum.is_super_admin(role.code)
            for role in roles
        )

    @staticmethod
    def _require_non_empty_codes(codes: tuple[str, ...], *, label: str) -> None:
        if not codes or any(not isinstance(code, str) or not code.strip() for code in codes):
            raise ConfigurationException(msg=f"{label}校验至少需要提供一个非空标识")

    @staticmethod
    def _require_authorization_revision(revision: int) -> int:
        if type(revision) is not int or revision < 0:
            raise IllegalArgumentException(
                msg="授权基线版本必须为非负整数",
                message_key="validation.system.authorization_revision_invalid",
            )
        return revision

    @staticmethod
    def _require_id_set(values: set[int], *, label: str) -> set[int]:
        if not isinstance(values, (set, frozenset)):
            raise IllegalArgumentException(msg=f"{label}必须为集合")
        if any(type(item) is not int or item <= 0 for item in values):
            raise IllegalArgumentException(msg=f"{label}必须全部为正整数")
        return set(values)

    async def _read_with_revision(self, reader):
        for _ in range(3):
            before = await self.revisions.current()
            value = await reader()
            after = await self.revisions.current()
            if before == after:
                return value, before
        raise ServiceException(
            GlobalErrorCodeConstants.CONFLICT,
            msg="授权状态正在并发变更，请稍后重试",
            message_key="system.permission.update_in_progress",
        )

    async def _lock_and_verify_revision(self, expected_revision: int) -> None:
        current_revision = await self.revisions.lock_current()
        if current_revision != expected_revision:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="授权数据已变更，请刷新后重试",
                message_key="system.permission.version_changed",
            )

    async def _resolve_effective_menus(
        self, menus: list[MenuDO], *, include_non_delegatable: bool
    ) -> list[MenuDO]:
        if not menus:
            return []
        raw_map = index_menus_by_id(menus)
        if has_missing_parent(menus, raw_map):
            catalog_map = index_menus_by_id(await self.menus.select_list())
            catalog_map.update(raw_map)
        else:
            catalog_map = raw_map
        return resolve_effective_menus(
            menus,
            catalog_map,
            include_non_delegatable=include_non_delegatable,
            is_delegatable=self.access_policy.is_delegatable_menu,
        )

    async def _resolve_effective_menus_from_primary(
        self, menus: list[MenuDO], *, include_non_delegatable: bool
    ) -> list[MenuDO]:
        if not menus:
            return []
        raw_map = index_menus_by_id(menus)
        if has_missing_parent(menus, raw_map):
            all_menus = list((await self.menus.read_from_primary(select(MenuDO))).scalars().all())
            catalog_map = index_menus_by_id(all_menus)
            catalog_map.update(raw_map)
        else:
            catalog_map = raw_map
        return resolve_effective_menus(
            menus,
            catalog_map,
            include_non_delegatable=include_non_delegatable,
            is_delegatable=self.access_policy.is_delegatable_menu,
        )

    async def _effective_menus_for_user(self, user_id: int) -> list[MenuDO]:
        if self.access_policy.is_owner(user_id):
            all_menus = await self.menus.select_list()
            catalog_map = index_menus_by_id(all_menus)
            return resolve_effective_menus(
                all_menus,
                catalog_map,
                include_non_delegatable=True,
                is_delegatable=self.access_policy.is_delegatable_menu,
            )
        roles = await self._roles(user_id)
        if not roles:
            return []
        granted_ids = {
            row.menu_id
            for row in await self.role_menu_mapper.select_list_by_role_ids(
                {role.id for role in roles}
            )
        }
        if not granted_ids:
            return []
        menus = await self.menus.select_by_ids(granted_ids)
        return await self._resolve_effective_menus(menus, include_non_delegatable=False)

    async def has_any_permissions(self, user_id: int, *permissions: str) -> bool:
        self._require_non_empty_codes(permissions, label="权限")
        if self.access_policy.is_owner(user_id):
            return True
        effective = await self._effective_menus_for_user(user_id)
        return any(menu.permission in permissions for menu in effective)

    async def has_any_permission(self, roles, permission: str) -> bool:
        self._require_non_empty_codes((permission,), label="权限")
        if self._super(roles):
            return True
        enabled_role_ids = {
            role.id
            for role in roles
            if role.status == StatusEnum.ENABLE.code and not RoleCodeEnum.is_super_admin(role.code)
        }
        if not enabled_role_ids:
            return False
        granted_ids = {
            row.menu_id
            for row in await self.role_menu_mapper.select_list_by_role_ids(enabled_role_ids)
        }
        if not granted_ids:
            return False
        menus = await self.menus.select_by_ids(granted_ids)
        effective = await self._resolve_effective_menus(menus, include_non_delegatable=False)
        return any(menu.permission == permission for menu in effective)

    async def has_any_roles(self, user_id: int, *roles: str) -> bool:
        self._require_non_empty_codes(roles, label="角色")
        granted = {role.code for role in await self._roles(user_id)}
        if self.access_policy.is_owner(user_id):
            granted.add(RoleCodeEnum.SUPER_ADMIN.code)
        return bool(set(roles) & granted)

    async def require_user_writable(self, user_id: int) -> None:
        """公开认证写入按目标账号的当前角色校验，不能依赖调用者的登录态。"""
        if await self.has_any_roles(user_id, RoleCodeEnum.READONLY.code):
            raise ServiceException(GlobalErrorCodeConstants.DEMO_DENY)

    async def get_role_menu_assignment(self, role_id: int) -> RoleMenuAssignment:
        """读取角色已存储的真实菜单关系及对应授权基线版本，供编辑回填使用。"""
        self.access_policy.require_owner()

        async def _load() -> frozenset[int]:
            role = await self.roles.select_by_id_from_primary(role_id)
            if role is None:
                raise ServiceException(ErrorCodeConstants.ROLE_NOT_EXISTS)
            rows = await self.role_menu_mapper.select_list_by_role_id_from_primary(role_id)
            return frozenset(row.menu_id for row in rows)

        menu_ids, revision = await self._read_with_revision(_load)
        return RoleMenuAssignment(
            role_id=role_id,
            menu_ids=menu_ids,
            authorization_revision=revision,
        )

    async def get_role_menu_list_by_role_id(self, role_id: int) -> set[int]:
        return await self.get_role_menu_list_by_role_ids({role_id})

    async def get_role_menu_list_by_role_ids(self, role_ids) -> set[int]:
        if not role_ids:
            return set()
        roles = await self.roles.select_by_ids(role_ids)
        if self._super(roles):
            all_menus = await self.menus.select_list()
            catalog_map = index_menus_by_id(all_menus)
            return {
                menu.id
                for menu in resolve_effective_menus(
                    all_menus,
                    catalog_map,
                    include_non_delegatable=True,
                    is_delegatable=self.access_policy.is_delegatable_menu,
                )
            }
        roles = [
            role
            for role in roles
            if role.status == StatusEnum.ENABLE.code and not RoleCodeEnum.is_super_admin(role.code)
        ]
        if not roles:
            return set()
        granted_ids = {
            row.menu_id
            for row in await self.role_menu_mapper.select_list_by_role_ids(
                {role.id for role in roles}
            )
        }
        if not granted_ids:
            return set()
        all_menus = await self.menus.select_list()
        catalog_map = index_menus_by_id(all_menus)
        granted_menus = [menu for menu in all_menus if menu.id in granted_ids]
        return {
            menu.id
            for menu in resolve_effective_menus(
                granted_menus,
                catalog_map,
                include_non_delegatable=False,
                is_delegatable=self.access_policy.is_delegatable_menu,
            )
        }

    @cache(SystemCacheKeyConstants.MENU_ROLE_ID_LIST, key="{{menu_id}}", ttl_seconds=3600)
    async def get_menu_role_id_list_by_menu_id_from_cache(self, menu_id: int) -> set[int]:
        return {row.role_id for row in await self.role_menu_mapper.select_list_by_menu_id(menu_id)}

    @transactional
    async def assign_user_role(
        self, user_id: int, role_ids: set[int], authorization_revision: int
    ) -> None:
        self.access_policy.require_owner()
        expected_revision = self._require_authorization_revision(authorization_revision)
        target_role_ids = self._require_id_set(role_ids, label="角色编号列表")
        await self._lock_and_verify_revision(expected_revision)
        if await self.users.select_by_id(user_id) is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        roles = await self.roles.select_by_ids(target_role_ids)
        if len(roles) != len(target_role_ids):
            raise ServiceException(ErrorCodeConstants.ROLE_NOT_EXISTS)
        owner = self.access_policy.is_owner(user_id)
        if any(RoleCodeEnum.is_super_admin(role.code) for role in roles) != owner:
            raise SecurityException(
                SecurityErrorCodes.DENIED,
                detail="超级管理员角色仅属于唯一作者，不能转授或移除",
                message_key="system.permission.owner_role",
            )
        current = await self.get_user_role_id_list_by_user_id(user_id)
        for role_id in target_role_ids - current:
            await self.user_role_mapper.insert(UserRoleDO(user_id=user_id, role_id=role_id))
        if current - target_role_ids:
            await self.user_role_mapper.delete_list_by_user_id_and_role_ids(
                user_id, current - target_role_ids
            )
        await self.revisions.advance()
        await self.events.invalidate_user_caches()

    async def get_user_role_assignment(self, user_id: int) -> UserRoleAssignment:
        """读取目标用户已存储的真实角色关系及对应授权基线版本，供编辑回填使用。"""
        self.access_policy.require_owner()

        async def _load() -> frozenset[int]:
            user = (
                await self.users.read_from_primary(
                    select(AdminUserDO).where(AdminUserDO.id == user_id)
                )
            ).scalar_one_or_none()
            if user is None:
                raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
            rows = await self.user_role_mapper.select_list_by_user_id_from_primary(user_id)
            return frozenset(row.role_id for row in rows)

        role_ids, revision = await self._read_with_revision(_load)
        return UserRoleAssignment(
            user_id=user_id,
            role_ids=role_ids,
            authorization_revision=revision,
        )

    async def get_user_role_id_list_by_user_id(self, user_id: int) -> set[int]:
        return {row.role_id for row in await self.user_role_mapper.select_list_by_user_id(user_id)}

    @cache(SystemCacheKeyConstants.USER_ROLE_ID_LIST, key="{{user_id}}", ttl_seconds=3600)
    async def get_user_role_id_list_by_user_id_from_cache(self, user_id: int) -> set[int]:
        return await self.get_user_role_id_list_by_user_id(user_id)

    async def get_enable_user_role_list_by_user_id_from_cache(self, user_id: int):
        return await self._roles(user_id)

    @transactional
    async def assign_role_data_scope(self, req: PermissionAssignRoleDataScopeReqVO) -> None:
        self.access_policy.require_owner()
        expected_revision = self._require_authorization_revision(req.authorization_revision)
        scope = DataScope.from_code(req.data_scope)
        if scope is DataScope.DEPT_CUSTOM:
            if req.data_scope_dept_ids is None:
                raise IllegalArgumentException(
                    msg="部门编号列表不能为空，当数据范围为 DEPT_CUSTOM 时",
                    message_key="validation.system.custom_departments_required",
                )
            dept_ids = self._require_id_set(req.data_scope_dept_ids, label="部门编号列表")
            if not dept_ids:
                raise IllegalArgumentException(
                    msg="部门编号列表不能为空，当数据范围为 DEPT_CUSTOM 时",
                    message_key="validation.system.custom_departments_required",
                )
            target_dept_ids = sorted(dept_ids)
        else:
            target_dept_ids = []
        await self._lock_and_verify_revision(expected_revision)
        role = await self.roles.select_by_id_for_update(req.role_id)
        if role is None:
            raise ServiceException(ErrorCodeConstants.ROLE_NOT_EXISTS)
        if RoleCodeEnum.is_super_admin(role.code):
            raise ServiceException(ErrorCodeConstants.ROLE_CAN_NOT_UPDATE_SYSTEM_TYPE_ROLE)
        if scope is DataScope.DEPT_CUSTOM and len(
            await self.departments.select_by_ids(target_dept_ids)
        ) != len(target_dept_ids):
            raise ServiceException(ErrorCodeConstants.DEPT_NOT_FOUND)
        await self.roles.update_by_id(
            RoleDO(
                id=req.role_id,
                data_scope=scope.code,
                data_scope_dept_ids=target_dept_ids,
            )
        )
        await self.revisions.advance()
        await self.events.invalidate_role_caches()

    async def get_dept_data_permission(self, user_id: int) -> DeptDataPermissionRespDTO:
        identity = self.security.require()
        if identity.account_id != str(user_id):
            raise SecurityException(
                SecurityErrorCodes.DENIED,
                detail="仅允许查询本人数据权限",
                message_key="system.permission.self_only",
            )
        rules = await self.data_rules(identity)
        result = DeptDataPermissionRespDTO(user_ids={user_id})
        for rule in rules:
            if rule.scope is DataScope.ALL:
                result.all = True
            elif rule.scope is DataScope.SELF:
                result.self_only = True
            elif rule.scope is DataScope.DEPT_CUSTOM:
                result.dept_ids.update(int(value) for value in rule.department_ids)
            elif identity.dept_id is not None:
                result.dept_ids.add(int(identity.dept_id))
                if rule.scope is DataScope.DEPT_AND_CHILD:
                    result.dept_ids.update(
                        int(value)
                        for value in await self.department_descendants(identity, identity.dept_id)
                    )
        if result.dept_ids:
            result.user_ids.update(
                int(value)
                for value in await self.department_memberships(
                    identity, frozenset(str(value) for value in result.dept_ids)
                )
            )
        return result

    @transactional
    async def assign_role_menu(
        self, role_id: int, menu_ids: set[int], authorization_revision: int
    ) -> None:
        """在锁内比对授权基线版本，校验角色和菜单范围后同步关系，并推进版本及缓存。"""
        self.access_policy.require_owner()
        expected_revision = self._require_authorization_revision(authorization_revision)
        target_menu_ids = self._require_id_set(menu_ids, label="菜单编号列表")
        await self._lock_and_verify_revision(expected_revision)
        role = await self.roles.select_by_id_for_update(role_id)
        if role is None:
            raise ServiceException(ErrorCodeConstants.ROLE_NOT_EXISTS)
        if RoleCodeEnum.is_super_admin(role.code):
            raise ServiceException(ErrorCodeConstants.ROLE_CAN_NOT_UPDATE_SYSTEM_TYPE_ROLE)
        menus = await self.menus.select_by_ids(target_menu_ids)
        if len(menus) != len(target_menu_ids):
            raise ServiceException(ErrorCodeConstants.MENU_NOT_EXISTS)
        if any(not self.access_policy.is_delegatable_menu(menu) for menu in menus):
            raise SecurityException(
                SecurityErrorCodes.DENIED,
                detail="角色菜单不能包含不可分配菜单",
                message_key="system.permission.unassignable_menu",
            )
        current = {
            row.menu_id for row in await self.role_menu_mapper.select_list_by_role_id(role_id)
        }
        await self.role_menu_mapper.sync_menu_ids(role_id, current, target_menu_ids)
        await self.revisions.advance()
        await self.events.invalidate_all()

    @transactional
    async def process_menu_deleted(self, menu_id: int) -> None:
        await self.role_menu_mapper.delete_list_by_menu_id(menu_id)
        await self.revisions.advance()
        await self.events.invalidate_menu_caches()

    @transactional
    async def process_role_deleted(self, role_id: int) -> None:
        await self.role_menu_mapper.delete_list_by_role_id(role_id)
        await self.user_role_mapper.delete_list_by_role_id(role_id)
        await self.revisions.advance()
        await self.events.invalidate_role_caches()

    @transactional
    async def process_user_deleted(self, user_id: int) -> None:
        await self.user_role_mapper.delete_list_by_user_id(user_id)
        await self.revisions.advance()
        await self.events.invalidate_user_caches()

    async def get_user_role_id_list_by_role_id(self, role_ids) -> set[int]:
        if not role_ids:
            return set()
        return {
            row.user_id for row in await self.user_role_mapper.select_list_by_role_ids(role_ids)
        }

    @cache(SystemCacheKeyConstants.USER_MENU_LIST, key="{{user_id}}", ttl_seconds=3600)
    async def get_user_menu_list_by_user_id_from_cache(self, user_id: int) -> set[int]:
        return {menu.id for menu in await self._effective_menus_for_user(user_id)}

    async def get_user_permission_codes(self, user_id: int) -> set[str]:
        """按目标用户现行有效菜单直接计算权限码集合，不依赖展示缓存。"""
        effective = await self._effective_menus_for_user(user_id)
        return {menu.permission for menu in effective if menu.permission}

    async def authorization_revision(self, session) -> str:
        if session.domain == "member":
            if session.realm is not SecurityRealm.ACCOUNT:
                raise SecurityException(SecurityErrorCodes.INVALID)
            provider = ApplicationContext.current().container.get_optional(
                MemberAuthSubjectProvider
            )
            if provider is None:
                raise SecurityException(SecurityErrorCodes.INVALID)
            expected_member_id = int(session.account_id)
            member = await provider.get_subject(expected_member_id)
            if member is None:
                raise SecurityException(SecurityErrorCodes.CREDENTIALS)
            if member.id != expected_member_id:
                raise SecurityException(SecurityErrorCodes.INVALID)
            if member.status != StatusEnum.ENABLE.code:
                raise SecurityException(SecurityErrorCodes.DISABLED)
            if member.credential_revision is None:
                raise ValueError("会员凭据版本缺失")
            return f"member:{member.credential_revision}"
        if session.domain != "admin":
            raise SecurityException(SecurityErrorCodes.INVALID)
        if session.realm is SecurityRealm.CLIENT:
            client_id = int(session.account_id.removeprefix("client:"))
            async with self.database.read_session(force_primary=True) as db:
                client = (
                    await db.execute(select(OAuth2ClientDO).where(OAuth2ClientDO.id == client_id))
                ).scalar_one_or_none()
                if client is None or client.credential_revision is None:
                    raise ValueError("客户端凭据版本缺失")
                version = (
                    await db.execute(
                        select(AuthorizationRevisionDO.revision).where(
                            AuthorizationRevisionDO.id == 1
                        )
                    )
                ).scalar_one_or_none()
                if version is None:
                    raise ValueError("缺少系统授权版本初始行")
                return f"{version}:{client.credential_revision}"
        if session.realm is not SecurityRealm.ACCOUNT:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return await self.authentication.authorization_revision(int(session.account_id))

    async def _check_revision(self, session):
        if await self.authorization_revision(session) != session.authorization_revision:
            raise SecurityException(SecurityErrorCodes.CREDENTIALS)

    async def permission_snapshot(self, session, *, binding: str) -> PermissionSnapshot:
        await self._check_revision(session)
        if session.domain == "member":
            if session.realm is not SecurityRealm.ACCOUNT:
                raise SecurityException(SecurityErrorCodes.INVALID)
            return PermissionSnapshot(
                binding=binding,
                revision=session.authorization_revision,
                permissions=frozenset(),
                roles=frozenset(),
            )
        if session.domain != "admin":
            raise SecurityException(SecurityErrorCodes.INVALID)
        if session.realm is SecurityRealm.CLIENT:
            async with self.database.read_session(force_primary=True) as db:
                client = (
                    await db.execute(
                        select(OAuth2ClientDO).where(
                            OAuth2ClientDO.id == int(session.account_id.removeprefix("client:"))
                        )
                    )
                ).scalar_one()
                permissions, roles = frozenset(client.authorities or []), frozenset()
        elif session.realm is SecurityRealm.ACCOUNT:
            role_list = await self._roles(int(session.account_id))
            roles = frozenset(role.code for role in role_list)
            if self.access_policy.is_owner(session.account_id):
                roles = roles | {RoleCodeEnum.SUPER_ADMIN.code}
                permissions = frozenset({"*:*:*"})
            elif not role_list:
                permissions = frozenset()
            else:
                statement = (
                    select(MenuDO)
                    .join(RoleMenuDO, MenuDO.id == RoleMenuDO.menu_id)
                    .where(RoleMenuDO.role_id.in_([role.id for role in role_list]))
                )
                raw_granted = list((await self.menus.read_from_primary(statement)).scalars().all())
                granted_menus: list[MenuDO] = []
                seen_ids: set[int] = set()
                for menu in raw_granted:
                    if menu.id not in seen_ids:
                        seen_ids.add(menu.id)
                        granted_menus.append(menu)
                effective = await self._resolve_effective_menus_from_primary(
                    granted_menus, include_non_delegatable=False
                )
                permissions = frozenset(menu.permission for menu in effective if menu.permission)
        else:
            raise SecurityException(SecurityErrorCodes.INVALID)
        await self._check_revision(session)
        return PermissionSnapshot(
            binding=binding,
            revision=session.authorization_revision,
            permissions=permissions,
            roles=roles,
        )

    async def data_rules(self, session) -> tuple[DataScopeRule, ...]:
        await self._check_revision(session)
        if session.domain == "member":
            if session.realm is not SecurityRealm.ACCOUNT:
                raise SecurityException(SecurityErrorCodes.INVALID)
            return (DataScopeRule(scope=DataScope.SELF),)
        if session.domain != "admin":
            raise SecurityException(SecurityErrorCodes.INVALID)
        if session.realm is SecurityRealm.CLIENT:
            return ()
        if session.realm is not SecurityRealm.ACCOUNT:
            raise SecurityException(SecurityErrorCodes.INVALID)
        rules = await self._account_rules(int(session.account_id))
        await self._check_revision(session)
        return rules

    async def _account_rules(self, user_id: int) -> tuple[DataScopeRule, ...]:
        if self.access_policy.is_owner(user_id):
            return (DataScopeRule(scope=DataScope.ALL),)
        roles = await self._roles(user_id)
        rules = tuple(
            DataScopeRule(
                scope=DataScope.from_code(role.data_scope),
                department_ids=frozenset(str(value) for value in role.data_scope_dept_ids)
                if role.data_scope == DataScope.DEPT_CUSTOM.code
                else frozenset(),
            )
            for role in roles
        )
        return rules if rules else (DataScopeRule(scope=DataScope.SELF),)

    async def can_view_current_user(self, user_id: int) -> bool:
        session = self.security.require()
        if session.domain != "admin" or session.realm is not SecurityRealm.ACCOUNT:
            raise SecurityException(SecurityErrorCodes.INVALID)
        current_id = int(session.account_id)
        if current_id == user_id:
            return False
        await self._check_revision(session)
        # 仍按当前员工的行权限查询，不借用被查询员工的身份。
        rows = await self.users.read_from_primary(
            select(AdminUserDO.id, AdminUserDO.dept_id).where(
                AdminUserDO.id.in_([current_id, user_id]),
                AdminUserDO.status == StatusEnum.ENABLE.code,
            )
        )
        departments = {key: dept for key, dept in rows.all()}
        if len(departments) != 2:
            return False
        rules = await self._account_rules(user_id)
        scopes = {rule.scope for rule in rules}
        if DataScope.ALL in scopes:
            await self._check_revision(session)
            return True
        allowed = {dept for rule in rules for dept in rule.department_ids}
        if scopes & {DataScope.DEPT_ONLY, DataScope.DEPT_AND_CHILD}:
            root = departments[user_id]
            if root is None:
                raise MissingPeerDepartmentException(DataPermissionErrorCodes.CONFIGURATION)
            allowed.add(str(root))
            if DataScope.DEPT_AND_CHILD in scopes:
                allowed.update(await self.department_descendants(session, str(root)))
        if allowed:
            return session.account_id in await self.department_memberships(
                session, frozenset(allowed)
            )
        await self._check_revision(session)
        return False

    async def department_descendants(self, session, department_id: str) -> frozenset[str]:
        await self._check_revision(session)
        root = int(department_id)
        if (
            await self.departments.read_from_primary(select(DeptDO.id).where(DeptDO.id == root))
        ).scalar_one_or_none() is None:
            raise ServiceException(ErrorCodeConstants.DEPT_NOT_FOUND)
        seen, pending = {root}, [root]
        while pending:
            children = list(
                (
                    await self.departments.read_from_primary(
                        select(DeptDO.id).where(DeptDO.parent_id.in_(pending))
                    )
                ).scalars()
            )
            if seen.intersection(children):
                raise ValueError("部门层级存在循环")
            seen.update(children)
            pending = children
        await self._check_revision(session)
        return frozenset(str(value) for value in seen - {root})

    async def department_memberships(
        self, session, department_ids: frozenset[str]
    ) -> frozenset[str]:
        await self._check_revision(session)
        ids = {int(value) for value in department_ids}
        existing = set(
            (
                await self.departments.read_from_primary(
                    select(DeptDO.id).where(DeptDO.id.in_(ids))
                )
            ).scalars()
        )
        if existing != ids:
            raise ServiceException(ErrorCodeConstants.DEPT_NOT_FOUND)
        result = await self.authentication.department_members(ids)
        await self._check_revision(session)
        return result

from typing import override

from framework.starter_di.public import Inject, service
from framework.starter_security.public import (
    SecurityContext,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
)
from module_system.config.system_settings import SystemSettings
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.dal.mapper.permission.menu_mapper import MenuMapper
from module_system.service.permission.system_access_policy_service import (
    SystemAccessPolicyService,
)


@service(interface=SystemAccessPolicyService)
class SystemAccessPolicyServiceImpl(SystemAccessPolicyService):
    """作者账号保护与可委派菜单范围。"""

    OWNER_PAGES = frozenset(
        {
            "system/menu/index",
            "system/dict/index",
            "system/mail/account/index",
            "system/mail/template/index",
            "system/oauth2/client/index",
            "infra/mq/index",
            "infra/dataSourceConfig/index",
            "infra/server/index",
            "infra/redis-monitor/index",
            "infra/redis-cache/index",
            "infra/codegen/index",
        }
    )
    OWNER_PERMISSIONS = frozenset(
        {
            "system:permission:assign-role-menu",
            "system:permission:assign-role-data-scope",
            "system:permission:assign-user-role",
        }
    )
    OWNER_PERMISSION_PREFIXES = (
        "system:permission:menu:",
        "system:dict:",
        "system:mail:account:",
        "system:mail:template:",
        "system:oauth2:client:",
        "infra:mq:",
        "infra:data-source:",
        "infra:codegen:",
        "infra:server:",
        "infra:cache:",
    )
    settings: SystemSettings = Inject()
    security: SecurityContext = Inject()
    menus: MenuMapper = Inject()

    @override
    def is_owner(self, user_id: int | str) -> bool:
        return str(user_id) == self.settings.owner_user_id

    @override
    def is_current_owner(self) -> bool:
        identity = self.security.require()
        return (
            identity.domain == "admin"
            and identity.realm is SecurityRealm.ACCOUNT
            and self.is_owner(identity.account_id)
        )

    @override
    def require_owner(self) -> None:
        if not self.is_current_owner():
            raise SecurityException(
                SecurityErrorCodes.DENIED,
                detail="仅作者超级管理员可执行此操作",
                message_key="system.permission.owner_required",
            )

    @override
    def protect_owner_account(self, user_id: int | str) -> None:
        if self.is_owner(user_id):
            self.require_owner()

    @override
    def is_delegatable_menu(self, menu: MenuDO) -> bool:
        """判断单个菜单行是否允许普通角色持有或展示。"""
        return (
            not any(character in menu.permission for character in "*?[")
            and menu.component not in self.OWNER_PAGES
            and menu.permission not in self.OWNER_PERMISSIONS
            and not menu.permission.startswith(self.OWNER_PERMISSION_PREFIXES)
        )

    @override
    async def delegatable_menu_ids(self) -> set[int]:
        """返回普通角色允许获授的菜单集合。"""
        menus = await self.menus.select_list()
        return {menu.id for menu in menus if self.is_delegatable_menu(menu)}

from __future__ import annotations

from typing import Protocol, runtime_checkable

from module_system.dal.dataobject.permission.menu_do import MenuDO


@runtime_checkable
class SystemAccessPolicyService(Protocol):
    """判断作者超级管理员身份，并计算可委派菜单范围。"""

    def is_owner(self, user_id: int | str) -> bool: ...

    def is_current_owner(self) -> bool: ...

    def require_owner(self) -> None: ...

    def protect_owner_account(self, user_id: int | str) -> None: ...

    def is_delegatable_menu(self, menu: MenuDO) -> bool: ...

    async def delegatable_menu_ids(self) -> set[int]: ...

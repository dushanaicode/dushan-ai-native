from __future__ import annotations

from collections import defaultdict
from typing import override

from framework.common.exception import ServiceException
from framework.starter_cache.public import CacheHandler, cache
from framework.starter_database.public import (
    SessionProvider,
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_i18n.public import I18nTranslator
from framework.starter_web.public import RequestContext
from module_system.controller.admin.permission.vo.menu.menu_list_req_vo import MenuListReqVO
from module_system.controller.admin.permission.vo.menu.menu_save_vo import MenuSaveVO
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.dal.mapper.permission.menu_mapper import MenuMapper
from module_system.dal.mapper.preset_search import matching_presets
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.permission.authorization_revision_service import (
    AuthorizationRevisionService,
)
from module_system.service.permission.menu_hierarchy import (
    VALID_PARENT_KINDS,
    has_missing_parent,
    index_menus_by_id,
    resolve_effective_menus_with_structural_ancestors,
)
from module_system.service.permission.menu_service import MenuService
from module_system.service.permission.permission_service import PermissionService
from module_system.service.permission.system_access_policy_service import (
    SystemAccessPolicyService,
)


@service(interface=MenuService)
class MenuServiceImpl(MenuService):
    revisions: AuthorizationRevisionService = Inject()
    cache_handler: CacheHandler = Inject()
    database: SessionProvider = Inject()
    menu_mapper: MenuMapper = Inject()
    permission_service: PermissionService = Inject()
    access_policy: SystemAccessPolicyService = Inject()
    translator: I18nTranslator = Inject()
    default_ttl: int = 3600

    def _display_menu(self, menu: MenuDO, source: MenuDO) -> MenuDO:
        """仅翻译种子原名。结构分组按原菜单识别，不修改会话中的实体或编辑值。"""
        if source.creator != "system":
            return menu
        match source.kind:
            case "group":
                key = f"menu.group.{source.path}"
            case "page":
                key = f"menu.page.{source.component_name}"
            case "action":
                key = f"menu.action.{source.permission}"
            case _:
                return menu
        if self.translator.catalog.resolve(key, "zh-CN") != source.name:
            return menu
        name = self.translator.translate_any_scope(
            key, RequestContext.current().accept_language, default=source.name
        )
        if name == menu.name:
            return menu
        # 只复制标量列，避免复制 ORM 会话的加载状态。
        result = MenuDO(**{col.key: getattr(menu, col.key) for col in MenuDO.__table__.columns})
        result.name = name
        return result

    def _register_cache_invalidation(self) -> None:
        async def _clear() -> None:
            for key in (
                SystemCacheKeyConstants.PERMISSION_MENU_ID_LIST,
                SystemCacheKeyConstants.USER_MENU_LIST,
            ):
                await self.cache_handler.delete_all(key)

        self.database.after_commit(
            _clear,
            required=True,
            name="system-cache",
        )

    @override
    @transactional
    async def create_menu(self, create_req_vo: MenuSaveVO) -> int:
        await self.revisions.advance()
        self._register_cache_invalidation()
        await self.validate_parent_menu(create_req_vo.parent_id, None)
        await self.validate_menu(create_req_vo.parent_id, create_req_vo.name, None)
        menu = MenuDO(
            **create_req_vo.to_write_dict(
                fields={
                    "id",
                    "name",
                    "permission",
                    "kind",
                    "sort",
                    "parent_id",
                    "path",
                    "icon",
                    "component",
                    "component_name",
                    "status",
                    "visible",
                    "keep_alive",
                    "always_show",
                    "url",
                    "data_permission",
                },
                exclude_unset=False,
            )
        )
        self.init_menu_property(menu)
        await self.menu_mapper.insert(menu)
        return menu.id

    @override
    @transactional
    async def update_menu(self, update_req_vo: MenuSaveVO) -> None:
        await self.revisions.advance()
        self._register_cache_invalidation()
        existing_menu = await self.menu_mapper.select_by_id(update_req_vo.id)
        if existing_menu is None:
            raise ServiceException(ErrorCodeConstants.MENU_NOT_EXISTS)
        await self.validate_parent_menu(update_req_vo.parent_id, update_req_vo.id)
        await self.validate_menu(update_req_vo.parent_id, update_req_vo.name, update_req_vo.id)
        values = update_req_vo.to_write_dict(
            fields={
                "id",
                "name",
                "permission",
                "kind",
                "sort",
                "parent_id",
                "path",
                "icon",
                "component",
                "component_name",
                "status",
                "visible",
                "keep_alive",
                "always_show",
                "url",
                "data_permission",
            },
        )
        for field in ("permission", "path", "icon"):
            if field in values and values[field] is None:
                values[field] = ""
        update_obj = MenuDO(**values)
        self.init_menu_property(update_obj)
        await self.menu_mapper.update_by_id(update_obj)

    @override
    @transactional
    async def update_status(self, menu_id: int, status: int) -> None:
        """更新菜单状态并同步失效菜单与用户菜单缓存。"""
        await self.revisions.advance()
        self._register_cache_invalidation()
        menu = await self.menu_mapper.select_by_id(menu_id)
        if menu is None:
            raise ServiceException(ErrorCodeConstants.MENU_NOT_EXISTS)
        update_obj = MenuDO(id=menu_id, status=status)
        await self.menu_mapper.update_by_id(update_obj)

    @override
    @transactional
    async def delete_menu(self, menu_id: int) -> None:
        await self.revisions.advance()
        self._register_cache_invalidation()
        count = await self.menu_mapper.select_count_by_parent_id(menu_id)
        if count > 0:
            raise ServiceException(ErrorCodeConstants.MENU_EXISTS_CHILDREN)
        menu = await self.menu_mapper.select_by_id(menu_id)
        if menu is None:
            raise ServiceException(ErrorCodeConstants.MENU_NOT_EXISTS)
        await self.menu_mapper.delete_by_id(menu_id)
        await self.permission_service.process_menu_deleted(menu_id)

    @override
    @transactional
    async def delete_menu_batch(self, menu_ids: list[int]) -> int:
        await self.revisions.advance()
        self._register_cache_invalidation()
        menus = await self.menu_mapper.select_by_ids(menu_ids)
        if len(menus) != len(menu_ids):
            raise ServiceException(ErrorCodeConstants.MENU_NOT_EXISTS)
        if await self.menu_mapper.count(MenuDO.parent_id.in_(menu_ids), MenuDO.id.not_in(menu_ids)):
            raise ServiceException(ErrorCodeConstants.MENU_EXISTS_CHILDREN)
        deleted_count = await self.menu_mapper.delete_by_ids(menu_ids)
        for menu_id in menu_ids:
            await self.permission_service.process_menu_deleted(menu_id)
        return deleted_count

    async def _filter_effective_menus(
        self, menu_list: list[MenuDO], *, include_action_ancestors: bool
    ) -> list[MenuDO]:
        if not menu_list:
            return []
        raw_map = index_menus_by_id(menu_list)
        if has_missing_parent(menu_list, raw_map):
            catalog_map = index_menus_by_id(await self.menu_mapper.select_list())
            catalog_map.update(raw_map)
        else:
            catalog_map = raw_map
        is_owner = self.access_policy.is_current_owner()
        effective = resolve_effective_menus_with_structural_ancestors(
            menu_list,
            catalog_map,
            include_non_delegatable=is_owner,
            is_delegatable=None if is_owner else self.access_policy.is_delegatable_menu,
            include_action_ancestors=include_action_ancestors,
        )
        return [self._display_menu(menu, catalog_map[menu.id]) for menu in effective]

    @override
    async def filter_disable_menus(self, menu_list: list[MenuDO]) -> list[MenuDO]:
        return await self._filter_effective_menus(menu_list, include_action_ancestors=False)

    @override
    async def filter_simple_menus(self, menu_list: list[MenuDO]) -> list[MenuDO]:
        return await self._filter_effective_menus(menu_list, include_action_ancestors=True)

    @override
    @cache(
        SystemCacheKeyConstants.PERMISSION_MENU_ID_LIST,
        key="permission:{{permission}}",
        ttl_seconds=default_ttl,
    )
    async def get_menu_id_list_by_permission_from_cache(self, permission: str) -> list[int]:
        """按权限码查询菜单编号，空列表同样缓存。"""
        menus: list[MenuDO] = await self.menu_mapper.select_list_by_permission(permission)
        return [menu.id for menu in menus]

    @override
    async def get_menu(self, menu_id: int) -> MenuDO | None:
        return await self.menu_mapper.select_by_id(menu_id)

    @override
    async def get_menu_list_by_req(self, req: MenuListReqVO | None = None) -> list[MenuDO]:
        matches = []
        if req is not None and req.name:
            matches = matching_presets(
                self.translator, RequestContext.current().accept_language, "menu.", req.name
            )
        menus = await self.menu_mapper.select_list_by_req(req, matches)
        return [self._display_menu(menu, menu) for menu in menus]

    @override
    async def get_menu_list(self) -> list[MenuDO]:
        return await self.menu_mapper.select_list()

    @override
    async def validate_parent_menu(self, parent_id: int | None, child_id: int | None) -> None:
        if parent_id is None or parent_id == MenuDO.ID_ROOT:
            return
        if child_id is not None and parent_id == child_id:
            raise ServiceException(ErrorCodeConstants.MENU_PARENT_ERROR)
        parent_menu = await self.menu_mapper.select_by_id(parent_id)
        if parent_menu is None:
            raise ServiceException(ErrorCodeConstants.MENU_PARENT_NOT_EXISTS)
        if parent_menu.kind not in VALID_PARENT_KINDS:
            raise ServiceException(ErrorCodeConstants.MENU_PARENT_NOT_DIR_OR_MENU)
        visited: set[int] = {parent_menu.id}
        current = parent_menu
        while True:
            current_parent_id = current.parent_id
            if current_parent_id is None:
                raise ValueError(f"菜单缺少父级编号: {current.id}")
            if current_parent_id == MenuDO.ID_ROOT:
                return
            if (child_id is not None and current_parent_id == child_id) or (
                current_parent_id in visited
            ):
                raise ServiceException(ErrorCodeConstants.MENU_PARENT_ERROR)
            ancestor = await self.menu_mapper.select_by_id(current_parent_id)
            if ancestor is None:
                raise ServiceException(ErrorCodeConstants.MENU_PARENT_NOT_EXISTS)
            visited.add(ancestor.id)
            current = ancestor

    @override
    async def validate_menu(self, parent_id: int | None, name: str, menu_id: int | None) -> None:
        menu = await self.menu_mapper.select_by_parent_id_and_name(parent_id, name)
        if menu is None:
            return
        if menu_id is None or menu.id != menu_id:
            raise ServiceException(ErrorCodeConstants.MENU_NAME_DUPLICATE)

    @override
    def init_menu_property(self, menu: MenuDO) -> None:
        if menu.kind == "action":
            menu.component = ""
            menu.component_name = ""
            menu.icon = ""
            menu.path = ""

    @override
    async def get_menu_list_by_ids(self, ids: set[int]) -> list[MenuDO]:
        return await self.menu_mapper.select_by_ids(ids)

    @override
    @cache(
        SystemCacheKeyConstants.PERMISSION_MENU_ID_LIST,
        key="batch-perms:{{permissions}}",
        ttl_seconds=default_ttl,
    )
    async def get_menu_ids_by_permissions(self, permissions: set[str]) -> dict[str, list[int]]:
        """按权限码分组查询菜单编号，空映射同样缓存。"""
        if not permissions:
            return {}
        menus = await self.menu_mapper.select_list_by_permissions(permissions)
        result: dict[str, list[int]] = defaultdict(list)
        for menu in menus:
            if menu.permission:
                result[menu.permission].append(menu.id)
        return dict(result)

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from framework.common.enums import StatusEnum
from module_system.dal.dataobject.permission.menu_do import MenuDO

VALID_PARENT_KINDS = frozenset({"group", "page"})
ROUTABLE_MENU_KINDS = frozenset({"group", "page", "link", "iframe"})


def index_menus_by_id(menus: Sequence[MenuDO]) -> dict[int, MenuDO]:
    """按编号建立菜单索引，发现重复编号立即报错。"""
    indexed: dict[int, MenuDO] = {}
    for menu in menus:
        if menu.id in indexed:
            raise ValueError(f"菜单数据存在重复编号: {menu.id}")
        indexed[menu.id] = menu
    return indexed


def has_missing_parent(menus: Sequence[MenuDO], indexed: Mapping[int, MenuDO]) -> bool:
    """判断候选项中是否存在尚未载入当前映射的非根父节点；缺失父级编号立即报错。"""
    missing = False
    for menu in menus:
        if menu.parent_id is None:
            raise ValueError(f"菜单缺少父级编号: {menu.id}")
        if menu.parent_id != MenuDO.ID_ROOT and menu.parent_id not in indexed:
            missing = True
    return missing


def walk_ancestors(menu: MenuDO, catalog: Mapping[int, MenuDO]) -> list[MenuDO] | None:
    """沿父链向上追溯至根节点；缺失父级编号或检测到循环直接报错，祖先缺失返回 None。"""
    ancestors: list[MenuDO] = []
    visited: set[int] = {menu.id}
    current = menu
    while True:
        parent_id = current.parent_id
        if parent_id is None:
            raise ValueError(f"菜单缺少父级编号: {current.id}")
        if parent_id == MenuDO.ID_ROOT:
            return ancestors
        if parent_id in visited:
            raise ValueError(f"菜单层级存在循环: {parent_id}")
        parent = catalog.get(parent_id)
        if parent is None:
            return None
        visited.add(parent.id)
        ancestors.append(parent)
        current = parent


def _has_valid_ancestors(ancestors: list[MenuDO] | None) -> bool:
    return ancestors is not None and all(
        ancestor.status == StatusEnum.ENABLE.code and ancestor.kind in VALID_PARENT_KINDS
        for ancestor in ancestors
    )


def resolve_effective_menus(
    candidates: Sequence[MenuDO],
    catalog: Mapping[int, MenuDO],
    *,
    include_non_delegatable: bool,
    is_delegatable: Callable[[MenuDO], bool] | None,
) -> list[MenuDO]:
    """统一求有效菜单集合：自身启用、允许授出、全部祖先存在且启用合法、无循环。"""
    if not include_non_delegatable and is_delegatable is None:
        raise ValueError("非所有者求有效菜单必须提供可授判定函数")
    seen_candidates: set[int] = set()
    effective: list[MenuDO] = []
    for menu in candidates:
        if menu.id in seen_candidates:
            raise ValueError(f"菜单数据存在重复编号: {menu.id}")
        seen_candidates.add(menu.id)
        ancestors = walk_ancestors(menu, catalog)
        if menu.status != StatusEnum.ENABLE.code:
            continue
        if not include_non_delegatable and not is_delegatable(menu):
            continue
        if not _has_valid_ancestors(ancestors):
            continue
        effective.append(menu)
    return effective


def resolve_effective_menus_with_structural_ancestors(
    candidates: Sequence[MenuDO],
    catalog: Mapping[int, MenuDO],
    *,
    include_non_delegatable: bool,
    is_delegatable: Callable[[MenuDO], bool] | None,
    include_action_ancestors: bool,
) -> list[MenuDO]:
    """求有效菜单并按投影用途补充无权、无专属组件的结构分组祖先。"""
    if not include_non_delegatable and is_delegatable is None:
        raise ValueError("非所有者求有效菜单必须提供可授判定函数")
    seen_candidates: set[int] = set()
    effective: list[MenuDO] = []
    effective_ids: set[int] = set()
    ancestors_to_wrap: list[tuple[MenuDO, list[MenuDO]]] = []

    for menu in candidates:
        if menu.id in seen_candidates:
            raise ValueError(f"菜单数据存在重复编号: {menu.id}")
        seen_candidates.add(menu.id)
        ancestors = walk_ancestors(menu, catalog)
        if menu.status != StatusEnum.ENABLE.code:
            continue
        if not include_non_delegatable and not is_delegatable(menu):
            continue
        if not _has_valid_ancestors(ancestors):
            continue
        effective.append(menu)
        effective_ids.add(menu.id)
        if ancestors and (include_action_ancestors or menu.kind in ROUTABLE_MENU_KINDS):
            ancestors_to_wrap.append((menu, ancestors))

    visible_ancestor_ids: set[int] = set()
    missing_ancestors: dict[int, MenuDO] = {}
    for child, ancestors in ancestors_to_wrap:
        for ancestor in ancestors:
            if ancestor.id in effective_ids:
                continue
            if ancestor.id not in missing_ancestors:
                missing_ancestors[ancestor.id] = ancestor
            if child.kind in ROUTABLE_MENU_KINDS and child.visible:
                visible_ancestor_ids.add(ancestor.id)

    structural_groups = [
        MenuDO(
            id=ancestor.id,
            name=ancestor.name,
            permission="",
            kind="group",
            sort=ancestor.sort,
            parent_id=ancestor.parent_id,
            path=ancestor.path,
            icon=ancestor.icon,
            component="",
            component_name="",
            status=StatusEnum.ENABLE.code,
            visible=ancestor.id in visible_ancestor_ids,
            keep_alive=False,
            always_show=True,
            url=None,
            data_permission=False,
        )
        for ancestor in missing_ancestors.values()
    ]
    return [*effective, *structural_groups]

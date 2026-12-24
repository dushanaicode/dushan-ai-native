from __future__ import annotations

import asyncio
from inspect import unwrap
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request

from fixtures.config_factory import ConfigFactory
from framework.common.enums import StatusEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.starter_di.public import ApplicationContext
from framework.starter_i18n.config.i18n_options import I18nOptions
from framework.starter_i18n.starter.i18n_starter import I18nStarter
from framework.starter_security.public import SecurityErrorCodes, SecurityException, SecurityRealm
from framework.starter_web.public import RequestContext
from module_system.api.permission.permission_api_impl import PermissionApiImpl
from module_system.controller.admin.permission.menu_controller import MenuController
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.auth.auth_admin_auth_service_impl import AuthAdminAuthServiceImpl
from module_system.service.permission.menu_service_impl import MenuServiceImpl
from module_system.service.permission.permission_cache_service_impl import (
    PermissionCacheServiceImpl,
)
from module_system.service.permission.permission_service_impl import PermissionServiceImpl
from module_system.service.permission.role_service import RoleService
from module_system.service.permission.role_service_impl import RoleServiceImpl
from module_system.service.permission.system_access_policy_service import (
    SystemAccessPolicyService,
)
from module_system.service.permission.system_access_policy_service_impl import (
    SystemAccessPolicyServiceImpl,
)
from module_system.spi.member.member_auth_subject_provider import MemberAuthSubjectProvider


def _scalars_result(rows):
    return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: list(rows)))


def _make_menu(
    menu_id: int,
    *,
    name: str | None = None,
    parent_id: int = 0,
    kind: str = "page",
    status: int = StatusEnum.ENABLE.code,
    permission: str = "",
    path: str | None = None,
    icon: str | None = "ep:menu",
    component: str = "",
    component_name: str = "",
    sort: int | None = None,
    visible: bool = True,
    keep_alive: bool = True,
    always_show: bool = True,
    url: str | None = None,
    data_permission: bool = False,
) -> MenuDO:
    if path is None:
        if kind == "action":
            path = ""
        elif parent_id == 0:
            path = f"/menu-{menu_id}"
        else:
            path = f"menu-{menu_id}"
    return MenuDO(
        id=menu_id,
        name=name if name is not None else f"菜单-{menu_id}",
        permission=permission,
        kind=kind,
        sort=menu_id if sort is None else sort,
        parent_id=parent_id,
        path=path,
        icon="" if kind == "action" else icon,
        component=component,
        component_name=component_name,
        status=status,
        visible=visible,
        keep_alive=keep_alive,
        always_show=always_show,
        url=url,
        data_permission=data_permission,
    )


def _make_access_policy(current_user_id: str, owner_user_id: str = "1"):
    access = SystemAccessPolicyServiceImpl()
    access.settings = SimpleNamespace(owner_user_id=owner_user_id)
    access.security = SimpleNamespace(
        require=lambda: SimpleNamespace(
            account_id=current_user_id,
            domain="admin",
            realm=SecurityRealm.ACCOUNT,
        )
    )
    return access


@pytest.mark.unit
async def test_validate_parent_menu_rejects_descendant_cycles_and_missing_ancestors():
    """更新父菜单时拒绝形成多跳循环、命中既有循环或祖先缺失。"""
    nodes = {
        10: _make_menu(10, kind="group", parent_id=0),
        11: _make_menu(11, kind="group", parent_id=10),
        12: _make_menu(12, kind="page", parent_id=11),
        20: _make_menu(20, kind="group", parent_id=21),
        21: _make_menu(21, kind="group", parent_id=20),
        30: _make_menu(30, kind="group", parent_id=999),
    }
    service = MenuServiceImpl()
    service.menu_mapper = SimpleNamespace(
        select_by_id=AsyncMock(side_effect=lambda menu_id: nodes.get(menu_id))
    )

    with pytest.raises(ServiceException) as direct_cycle:
        await service.validate_parent_menu(11, 10)
    assert direct_cycle.value.error_code is ErrorCodeConstants.MENU_PARENT_ERROR

    with pytest.raises(ServiceException) as deep_cycle:
        await service.validate_parent_menu(12, 10)
    assert deep_cycle.value.error_code is ErrorCodeConstants.MENU_PARENT_ERROR

    with pytest.raises(ServiceException) as existing_cycle:
        await service.validate_parent_menu(20, 40)
    assert existing_cycle.value.error_code is ErrorCodeConstants.MENU_PARENT_ERROR

    with pytest.raises(ServiceException) as missing_ancestor:
        await service.validate_parent_menu(30, 40)
    assert missing_ancestor.value.error_code is ErrorCodeConstants.MENU_PARENT_NOT_EXISTS


@pytest.mark.unit
async def test_disabled_ancestor_invalidates_descendants_across_all_permission_views():
    """停用父级菜单后，子页和子按钮在菜单树、授权快照、鉴权判断与权限码查询中统一失效。"""
    disabled_parent = _make_menu(
        10,
        kind="group",
        parent_id=0,
        status=StatusEnum.DISABLE.code,
        path="/ops",
    )
    child_page = _make_menu(
        11,
        kind="page",
        parent_id=10,
        status=StatusEnum.ENABLE.code,
        permission="biz:item:query",
        path="item",
        component="biz/item/index",
    )
    child_action = _make_menu(
        12,
        kind="action",
        parent_id=11,
        status=StatusEnum.ENABLE.code,
        permission="biz:item:update",
    )
    catalog = [disabled_parent, child_page, child_action]
    granted = [child_page, child_action]

    operator = SimpleNamespace(
        id=2,
        account_id="2",
        domain="admin",
        realm=SecurityRealm.ACCOUNT,
        authorization_revision="5:1",
        username="operator",
        nickname="操作员",
        avatar="",
        dept_id=None,
    )
    role = SimpleNamespace(id=7, code="operator", status=StatusEnum.ENABLE.code)
    access = _make_access_policy("2")

    async def read_primary(stmt):
        text = str(stmt)
        if "system_role_menu" in text:
            return _scalars_result(granted)
        return _scalars_result(catalog)

    menu_mapper = SimpleNamespace(
        select_list=AsyncMock(return_value=catalog),
        select_list_by_req=AsyncMock(return_value=[child_page, child_action]),
        select_by_ids=AsyncMock(side_effect=lambda ids: [m for m in catalog if m.id in ids]),
        read_from_primary=AsyncMock(side_effect=read_primary),
    )
    access.menus = menu_mapper

    menu_service = MenuServiceImpl()
    menu_service.access_policy = access
    menu_service.menu_mapper = menu_mapper

    perm_service = PermissionServiceImpl()
    perm_service.access_policy = access
    perm_service.menus = menu_mapper
    perm_service.authentication = SimpleNamespace(
        authorization_revision=AsyncMock(return_value=operator.authorization_revision)
    )
    perm_service.roles = SimpleNamespace(
        read_from_primary=AsyncMock(return_value=_scalars_result([role])),
        select_by_ids=AsyncMock(return_value=[role]),
    )
    perm_service.user_role_mapper = SimpleNamespace(
        select_list_by_user_id=AsyncMock(return_value=[SimpleNamespace(role_id=7)])
    )
    perm_service.role_menu_mapper = SimpleNamespace(
        select_list_by_role_ids=AsyncMock(
            return_value=[SimpleNamespace(menu_id=11), SimpleNamespace(menu_id=12)]
        )
    )

    perm_api = PermissionApiImpl()
    perm_api.permission_service = perm_service
    perm_api.menu_service = menu_service

    auth_service = AuthAdminAuthServiceImpl()
    auth_service.user_service = SimpleNamespace(get_user=AsyncMock(return_value=operator))
    auth_service.permission_service = perm_service
    auth_service.menu_service = menu_service

    snapshot = await perm_service.permission_snapshot(operator, binding="operator")
    assert snapshot.permissions == frozenset()

    info = await auth_service.get_permission_info(operator.id)
    assert info.menus == []
    assert info.permissions == []

    assert await perm_service.get_role_menu_list_by_role_ids({7}) == set()
    assert await perm_service.has_any_permissions(operator.id, "biz:item:query") is False
    assert await perm_service.has_any_permissions(operator.id, "biz:item:update") is False
    assert await perm_service.has_any_permission([role], "biz:item:update") is False
    assert (
        await unwrap(PermissionServiceImpl.get_user_menu_list_by_user_id_from_cache)(
            perm_service, operator.id
        )
        == set()
    )
    assert await perm_api.get_user_permission_codes(operator.id) == set()

    simple = await MenuController.get_menu_simple_list(menu_service, access)
    assert simple.data == []


@pytest.mark.unit
async def test_exclusive_parent_acts_as_permissionless_group_and_keeps_views_consistent():
    """启用的专属父页下挂普通子页与动作时，普通用户可见无权分组与子页，快照与实际动作一致。"""
    exclusive_parent = _make_menu(
        10,
        name="专属管理",
        kind="page",
        parent_id=0,
        permission="system:permission:menu:query",
        path="/exclusive",
        icon="ep:lock",
        component="system/menu/index",
        component_name="SystemMenu",
        visible=False,
    )
    child_page = _make_menu(
        11,
        name="业务子页",
        kind="page",
        parent_id=10,
        permission="biz:report:query",
        path="report",
        icon="ep:document",
        component="biz/report/index",
        component_name="BizReport",
        visible=True,
    )
    child_action = _make_menu(
        12,
        name="导出报表",
        kind="action",
        parent_id=11,
        permission="biz:report:export",
    )
    direct_action = _make_menu(
        13,
        name="触发统计",
        kind="action",
        parent_id=10,
        permission="biz:stat:run",
    )
    catalog = [exclusive_parent, child_page, child_action, direct_action]
    granted = [child_page, child_action, direct_action]

    operator = SimpleNamespace(
        id=2,
        account_id="2",
        domain="admin",
        realm=SecurityRealm.ACCOUNT,
        authorization_revision="9:1",
        username="operator",
        nickname="普通操作员",
        avatar="",
        dept_id=None,
    )
    role_a = SimpleNamespace(id=7, code="analyst", status=StatusEnum.ENABLE.code)
    role_b = SimpleNamespace(id=8, code="reviewer", status=StatusEnum.ENABLE.code)
    access = _make_access_policy("2")

    async def read_primary(stmt):
        text = str(stmt)
        if "system_role_menu" in text:
            # 模拟多角色 JOIN 返回重复行，验证快照去重不误报重复菜单
            return _scalars_result([*granted, child_page])
        return _scalars_result(catalog)

    menu_mapper = SimpleNamespace(
        select_list=AsyncMock(return_value=catalog),
        select_list_by_req=AsyncMock(return_value=catalog),
        select_by_ids=AsyncMock(side_effect=lambda ids: [m for m in catalog if m.id in ids]),
        read_from_primary=AsyncMock(side_effect=read_primary),
    )
    access.menus = menu_mapper

    menu_service = MenuServiceImpl()
    menu_service.access_policy = access
    menu_service.menu_mapper = menu_mapper

    perm_service = PermissionServiceImpl()
    perm_service.access_policy = access
    perm_service.menus = menu_mapper
    perm_service.authentication = SimpleNamespace(
        authorization_revision=AsyncMock(return_value=operator.authorization_revision)
    )
    perm_service.roles = SimpleNamespace(
        read_from_primary=AsyncMock(return_value=_scalars_result([role_a, role_b])),
        select_by_ids=AsyncMock(return_value=[role_a, role_b]),
    )
    perm_service.user_role_mapper = SimpleNamespace(
        select_list_by_user_id=AsyncMock(
            return_value=[SimpleNamespace(role_id=7), SimpleNamespace(role_id=8)]
        )
    )
    perm_service.role_menu_mapper = SimpleNamespace(
        select_list_by_role_ids=AsyncMock(
            return_value=[SimpleNamespace(menu_id=m.id) for m in granted]
        )
    )

    perm_api = PermissionApiImpl()
    perm_api.permission_service = perm_service
    perm_api.menu_service = menu_service

    auth_service = AuthAdminAuthServiceImpl()
    auth_service.user_service = SimpleNamespace(get_user=AsyncMock(return_value=operator))
    auth_service.permission_service = perm_service
    auth_service.menu_service = menu_service

    expected_permissions = {"biz:report:query", "biz:report:export", "biz:stat:run"}

    info = await auth_service.get_permission_info(operator.id)
    assert set(info.permissions) == expected_permissions
    assert "system:permission:menu:query" not in info.permissions
    assert len(info.menus) == 1
    parent_vo = info.menus[0]
    assert parent_vo.id == "10"
    assert parent_vo.kind == "group"
    assert parent_vo.component == ""
    assert parent_vo.component_name == ""
    assert parent_vo.visible is True
    assert parent_vo.children is not None and len(parent_vo.children) == 1
    assert parent_vo.children[0].id == "11"
    assert parent_vo.children[0].kind == "page"
    assert parent_vo.children[0].component == "biz/report/index"

    snapshot = await perm_service.permission_snapshot(operator, binding="operator")
    assert snapshot.permissions == frozenset(expected_permissions)
    assert "system:permission:menu:query" not in snapshot.permissions

    assert await perm_service.has_any_permissions(operator.id, "biz:report:export") is True
    assert await perm_service.has_any_permissions(operator.id, "biz:stat:run") is True
    assert (
        await perm_service.has_any_permissions(operator.id, "system:permission:menu:query") is False
    )
    assert await perm_api.get_user_permission_codes(operator.id) == expected_permissions

    # 精简菜单列表对普通用户也必须保持专属父级 delegatable=False
    simple = await MenuController.get_menu_simple_list(menu_service, access)
    simple_by_id = {item.id: item for item in simple.data}
    assert simple_by_id["10"].delegatable is False
    assert simple_by_id["10"].kind == "group"
    assert simple_by_id["11"].delegatable is True
    assert simple_by_id["12"].delegatable is True
    assert simple_by_id["13"].delegatable is True

    # 仅授出挂在专属父节点下的按钮时，不下发空分组目录，动作权限保持一致
    only_action = await menu_service.filter_disable_menus([direct_action])
    assert [m.id for m in only_action] == [13]


@pytest.mark.unit
async def test_cyclic_menu_data_raises_value_error_consistently():
    """脏数据出现菜单成环时，过滤与授权计算统一报错，不陷入递归也不静默放行。"""
    node_a = _make_menu(10, kind="group", parent_id=11, permission="biz:a:view")
    node_b = _make_menu(11, kind="group", parent_id=10, permission="biz:b:view")
    cycle = [node_a, node_b]

    operator = SimpleNamespace(
        id=2,
        account_id="2",
        domain="admin",
        realm=SecurityRealm.ACCOUNT,
        authorization_revision="1:1",
    )
    role = SimpleNamespace(id=7, code="operator", status=StatusEnum.ENABLE.code)
    access = _make_access_policy("2")
    menu_mapper = SimpleNamespace(
        select_list=AsyncMock(return_value=cycle),
        select_by_ids=AsyncMock(return_value=cycle),
        read_from_primary=AsyncMock(return_value=_scalars_result(cycle)),
    )
    access.menus = menu_mapper

    menu_service = MenuServiceImpl()
    menu_service.access_policy = access
    menu_service.menu_mapper = menu_mapper

    perm_service = PermissionServiceImpl()
    perm_service.access_policy = access
    perm_service.menus = menu_mapper
    perm_service.authentication = SimpleNamespace(
        authorization_revision=AsyncMock(return_value=operator.authorization_revision)
    )
    perm_service.roles = SimpleNamespace(
        read_from_primary=AsyncMock(return_value=_scalars_result([role])),
        select_by_ids=AsyncMock(return_value=[role]),
    )
    perm_service.role_menu_mapper = SimpleNamespace(
        select_list_by_role_ids=AsyncMock(
            return_value=[SimpleNamespace(menu_id=10), SimpleNamespace(menu_id=11)]
        )
    )

    with pytest.raises(ValueError, match="循环"):
        await menu_service.filter_disable_menus(cycle)
    with pytest.raises(ValueError, match="循环"):
        await perm_service.permission_snapshot(operator, binding="operator")
    with pytest.raises(ValueError, match="循环"):
        await perm_service.get_role_menu_list_by_role_ids({7})
    with pytest.raises(ValueError, match="循环"):
        await perm_service.has_any_permissions(operator.id, "biz:a:view")


@pytest.mark.unit
async def test_user_menu_and_permission_code_queries_follow_target_subject_not_caller():
    """按目标用户计算有效菜单与权限码，不受当前调用者是否为所有者影响。"""
    exclusive_menu = _make_menu(
        10,
        kind="page",
        parent_id=0,
        permission="system:permission:menu:query",
        component="system/menu/index",
    )
    regular_menu = _make_menu(
        11,
        kind="action",
        parent_id=0,
        permission="biz:order:query",
    )
    disabled_menu = _make_menu(
        12,
        kind="action",
        parent_id=0,
        status=StatusEnum.DISABLE.code,
        permission="biz:order:delete",
    )
    catalog = [exclusive_menu, regular_menu, disabled_menu]
    super_role = SimpleNamespace(id=1, code="super_admin", status=StatusEnum.ENABLE.code)
    regular_role = SimpleNamespace(id=7, code="staff", status=StatusEnum.ENABLE.code)

    # 当前调用者是所有者（1），但查询目标是普通用户（2）
    owner_caller_access = _make_access_policy(current_user_id="1", owner_user_id="1")
    menu_mapper = SimpleNamespace(
        select_list=AsyncMock(return_value=catalog),
        select_by_ids=AsyncMock(side_effect=lambda ids: [m for m in catalog if m.id in ids]),
    )
    owner_caller_access.menus = menu_mapper

    perm_service = PermissionServiceImpl()
    perm_service.access_policy = owner_caller_access
    perm_service.menus = menu_mapper
    perm_service.roles = SimpleNamespace(
        read_from_primary=AsyncMock(return_value=_scalars_result([super_role, regular_role])),
        select_by_ids=AsyncMock(return_value=[super_role, regular_role]),
    )
    perm_service.user_role_mapper = SimpleNamespace(
        select_list_by_user_id=AsyncMock(
            return_value=[SimpleNamespace(role_id=1), SimpleNamespace(role_id=7)]
        )
    )
    perm_service.role_menu_mapper = SimpleNamespace(
        select_list_by_role_ids=AsyncMock(
            return_value=[
                SimpleNamespace(menu_id=10),
                SimpleNamespace(menu_id=11),
                SimpleNamespace(menu_id=12),
            ]
        )
    )

    menu_service = MenuServiceImpl()
    menu_service.access_policy = owner_caller_access
    menu_service.menu_mapper = menu_mapper

    perm_api = PermissionApiImpl()
    perm_api.permission_service = perm_service
    perm_api.menu_service = menu_service

    # 即使当前调用者是 owner，查普通目标（user_id=2）也不能把超管或停用菜单算给目标
    target_menu_ids = await unwrap(PermissionServiceImpl.get_user_menu_list_by_user_id_from_cache)(
        perm_service, 2
    )
    assert target_menu_ids == {11}
    assert await perm_api.get_user_permission_codes(2) == {"biz:order:query"}

    # 反之，当调用者是普通用户（2）而查询目标是所有者（1）时，应按目标所有者返回全部启用有效菜单
    staff_caller_access = _make_access_policy(current_user_id="2", owner_user_id="1")
    staff_caller_access.menus = menu_mapper
    perm_service.access_policy = staff_caller_access
    owner_menu_ids = await unwrap(PermissionServiceImpl.get_user_menu_list_by_user_id_from_cache)(
        perm_service, 1
    )
    assert owner_menu_ids == {10, 11}
    assert await perm_api.get_user_permission_codes(1) == {
        "system:permission:menu:query",
        "biz:order:query",
    }


@pytest.mark.unit
async def test_role_and_menu_changes_invalidate_user_menu_cache_and_unused_entries_removed():
    """角色与菜单变更统一失效用户菜单缓存，且已移除无调用的旧入口。"""
    assert not hasattr(RoleService, "update_role_data_scope")
    assert not hasattr(RoleServiceImpl, "update_role_data_scope")
    assert not hasattr(SystemAccessPolicyService, "menu_ids")
    assert not hasattr(SystemAccessPolicyServiceImpl, "menu_ids")

    deleted_keys: list[str] = []
    callbacks = []

    cache_service = PermissionCacheServiceImpl()
    cache_service.cache = SimpleNamespace(
        delete_all=AsyncMock(side_effect=lambda key: deleted_keys.append(key))
    )
    cache_service.database = SimpleNamespace(
        after_commit=lambda callback, **_kwargs: callbacks.append(callback)
    )
    await cache_service.invalidate_role_caches()
    for cb in callbacks:
        await cb()
    assert SystemCacheKeyConstants.USER_MENU_LIST in deleted_keys

    menu_deleted_keys: list[str] = []
    menu_callbacks = []
    menu_service = MenuServiceImpl()
    menu_service.revisions = SimpleNamespace(advance=AsyncMock())
    menu_service.cache_handler = SimpleNamespace(
        delete_all=AsyncMock(side_effect=lambda key: menu_deleted_keys.append(key))
    )
    menu_service.database = SimpleNamespace(
        after_commit=lambda callback, **_kwargs: menu_callbacks.append(callback)
    )
    menu_service.menu_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=_make_menu(11)),
        update_by_id=AsyncMock(),
    )
    await unwrap(MenuServiceImpl.update_status)(menu_service, 11, StatusEnum.DISABLE.code)
    assert menu_callbacks, "update_status 必须登记提交后缓存失效"
    for cb in menu_callbacks:
        await cb()
    assert SystemCacheKeyConstants.PERMISSION_MENU_ID_LIST in menu_deleted_keys
    assert SystemCacheKeyConstants.USER_MENU_LIST in menu_deleted_keys


@pytest.mark.unit
async def test_super_admin_role_is_readonly_for_menu_and_data_scope_assignment():
    """内置超级管理员角色作为分配目标时，菜单权限与数据权限写入必须直接拒绝且零写入。"""
    super_role = SimpleNamespace(id=1, code="super_admin", status=StatusEnum.ENABLE.code)
    service = PermissionServiceImpl()
    service.access_policy = SimpleNamespace(require_owner=Mock(), is_delegatable_menu=Mock())
    service.revisions = SimpleNamespace(
        lock_current=AsyncMock(return_value=3),
        advance=AsyncMock(),
    )
    service.roles = SimpleNamespace(
        select_by_id_for_update=AsyncMock(return_value=super_role),
        update_by_id=AsyncMock(),
    )
    service.menus = SimpleNamespace(select_by_ids=AsyncMock(return_value=[_make_menu(11)]))
    service.departments = SimpleNamespace(select_by_ids=AsyncMock(return_value=[]))
    service.role_menu_mapper = SimpleNamespace(
        select_list_by_role_id=AsyncMock(return_value=[]),
        sync_menu_ids=AsyncMock(),
    )
    service.events = SimpleNamespace(
        invalidate_all=AsyncMock(),
        invalidate_role_caches=AsyncMock(),
    )

    with pytest.raises(ServiceException) as menu_err:
        await unwrap(PermissionServiceImpl.assign_role_menu)(service, 1, {11}, 3)
    assert menu_err.value.error_code is ErrorCodeConstants.ROLE_CAN_NOT_UPDATE_SYSTEM_TYPE_ROLE
    service.role_menu_mapper.sync_menu_ids.assert_not_awaited()
    service.revisions.advance.assert_not_awaited()
    service.events.invalidate_all.assert_not_awaited()

    req = SimpleNamespace(
        role_id=1,
        data_scope=1,
        data_scope_dept_ids=None,
        authorization_revision=3,
    )
    with pytest.raises(ServiceException) as scope_err:
        await unwrap(PermissionServiceImpl.assign_role_data_scope)(service, req)
    assert scope_err.value.error_code is ErrorCodeConstants.ROLE_CAN_NOT_UPDATE_SYSTEM_TYPE_ROLE
    service.roles.update_by_id.assert_not_awaited()
    service.revisions.advance.assert_not_awaited()
    service.events.invalidate_role_caches.assert_not_awaited()


@pytest.mark.unit
async def test_authorization_revision_rejects_mismatched_member_and_missing_version_row_while_keeping_zero(
    monkeypatch,
):
    """会员 SPI 错号直接拒绝，全局版本缺行或空版本拒绝，合法零值完整保留。"""
    service = PermissionServiceImpl()
    member_session = SimpleNamespace(
        account_id="100",
        domain="member",
        realm=SecurityRealm.ACCOUNT,
    )

    wrong_provider = SimpleNamespace(
        get_subject=AsyncMock(
            return_value=SimpleNamespace(
                id=999,
                status=StatusEnum.ENABLE.code,
                credential_revision=0,
            )
        )
    )
    monkeypatch.setattr(
        ApplicationContext,
        "current",
        staticmethod(
            lambda: SimpleNamespace(
                container=SimpleNamespace(
                    get_optional=lambda iface: (
                        wrong_provider if iface is MemberAuthSubjectProvider else None
                    )
                )
            )
        ),
    )
    with pytest.raises(SecurityException) as wrong_err:
        await service.authorization_revision(member_session)
    assert wrong_err.value.error_code is SecurityErrorCodes.INVALID

    zero_provider = SimpleNamespace(
        get_subject=AsyncMock(
            return_value=SimpleNamespace(
                id=100,
                status=StatusEnum.ENABLE.code,
                credential_revision=0,
            )
        )
    )
    monkeypatch.setattr(
        ApplicationContext,
        "current",
        staticmethod(
            lambda: SimpleNamespace(
                container=SimpleNamespace(
                    get_optional=lambda iface: (
                        zero_provider if iface is MemberAuthSubjectProvider else None
                    )
                )
            )
        ),
    )
    assert await service.authorization_revision(member_session) == "member:0"

    none_rev_provider = SimpleNamespace(
        get_subject=AsyncMock(
            return_value=SimpleNamespace(
                id=100,
                status=StatusEnum.ENABLE.code,
                credential_revision=None,
            )
        )
    )
    monkeypatch.setattr(
        ApplicationContext,
        "current",
        staticmethod(
            lambda: SimpleNamespace(
                container=SimpleNamespace(
                    get_optional=lambda iface: (
                        none_rev_provider if iface is MemberAuthSubjectProvider else None
                    )
                )
            )
        ),
    )
    with pytest.raises(ValueError):
        await service.authorization_revision(member_session)

    # 客户端分支：合法 0 保留、缺失版本行或空版本拒绝
    client_session = SimpleNamespace(
        account_id="client:42",
        domain="admin",
        realm=SecurityRealm.CLIENT,
    )

    class _FakeDbSession:
        def __init__(self, responses):
            self._responses = list(responses)

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def execute(self, _stmt):
            value = self._responses.pop(0)
            return SimpleNamespace(
                scalar_one=lambda: value,
                scalar_one_or_none=lambda: value,
            )

    service.database = SimpleNamespace(
        read_session=lambda **_kwargs: _FakeDbSession(
            [SimpleNamespace(id=42, credential_revision=0), 0]
        )
    )
    assert await service.authorization_revision(client_session) == "0:0"

    service.database = SimpleNamespace(
        read_session=lambda **_kwargs: _FakeDbSession(
            [SimpleNamespace(id=42, credential_revision=0), None]
        )
    )
    with pytest.raises(ValueError, match="授权版本"):
        await service.authorization_revision(client_session)

    service.database = SimpleNamespace(read_session=lambda **_kwargs: _FakeDbSession([None]))
    with pytest.raises(ValueError, match="客户端凭据版本"):
        await service.authorization_revision(client_session)

    service.database = SimpleNamespace(
        read_session=lambda **_kwargs: _FakeDbSession(
            [SimpleNamespace(id=42, credential_revision=None)]
        )
    )
    with pytest.raises(ValueError, match="客户端凭据版本"):
        await service.authorization_revision(client_session)


@pytest.mark.unit
async def test_missing_parent_id_none_fails_fast_across_menu_and_permission_paths():
    """非空字段 parent_id 缺失为 None 时直接报错，不得静默当作根节点放行。"""
    broken_menu = _make_menu(
        50,
        kind="page",
        parent_id=0,
        permission="biz:broken:view",
        component="biz/broken/index",
    )
    broken_menu.parent_id = None
    broken_parent = _make_menu(51, kind="group", parent_id=0)
    broken_parent.parent_id = None

    operator = SimpleNamespace(
        id=2,
        account_id="2",
        domain="admin",
        realm=SecurityRealm.ACCOUNT,
        authorization_revision="1:1",
    )
    role = SimpleNamespace(id=7, code="operator", status=StatusEnum.ENABLE.code)
    access = _make_access_policy("2")
    menu_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=broken_parent),
        select_list=AsyncMock(return_value=[broken_menu]),
        read_from_primary=AsyncMock(return_value=_scalars_result([broken_menu])),
    )
    access.menus = menu_mapper

    menu_service = MenuServiceImpl()
    menu_service.access_policy = access
    menu_service.menu_mapper = menu_mapper

    perm_service = PermissionServiceImpl()
    perm_service.access_policy = access
    perm_service.menus = menu_mapper
    perm_service.authentication = SimpleNamespace(
        authorization_revision=AsyncMock(return_value=operator.authorization_revision)
    )
    perm_service.roles = SimpleNamespace(
        read_from_primary=AsyncMock(return_value=_scalars_result([role]))
    )

    with pytest.raises(ValueError, match="父级编号"):
        await menu_service.filter_disable_menus([broken_menu])
    with pytest.raises(ValueError, match="父级编号"):
        await perm_service.permission_snapshot(operator, binding="operator")
    with pytest.raises(ValueError, match="父级编号"):
        await menu_service.validate_parent_menu(51, 52)


@pytest.mark.unit
async def test_simple_list_keeps_parent_group_for_action_only_under_exclusive_parent_without_empty_auth_group():
    """专属父节点下仅挂普通按钮时，simple-list 带回不可授父分组无孤儿，认证树不下发空目录，停用超管不放行。"""
    exclusive_parent = _make_menu(
        10,
        name="专属管理",
        kind="page",
        parent_id=0,
        permission="system:permission:menu:query",
        path="/exclusive",
        icon="ep:lock",
        component="system/menu/index",
        component_name="SystemMenu",
    )
    direct_action = _make_menu(
        13,
        name="仅按钮子项",
        kind="action",
        parent_id=10,
        permission="biz:stat:run",
    )
    catalog = [exclusive_parent, direct_action]
    operator = SimpleNamespace(
        id=2,
        account_id="2",
        domain="admin",
        realm=SecurityRealm.ACCOUNT,
        authorization_revision="1:1",
        username="operator",
        nickname="普通操作员",
        avatar="",
        dept_id=None,
    )
    role = SimpleNamespace(id=7, code="operator", status=StatusEnum.ENABLE.code)
    access = _make_access_policy("2")
    menu_mapper = SimpleNamespace(
        select_list=AsyncMock(return_value=catalog),
        select_list_by_req=AsyncMock(return_value=catalog),
        select_by_ids=AsyncMock(side_effect=lambda ids: [m for m in catalog if m.id in ids]),
    )
    access.menus = menu_mapper

    menu_service = MenuServiceImpl()
    menu_service.access_policy = access
    menu_service.menu_mapper = menu_mapper

    perm_service = PermissionServiceImpl()
    perm_service.access_policy = access
    perm_service.menus = menu_mapper
    perm_service.roles = SimpleNamespace(
        read_from_primary=AsyncMock(return_value=_scalars_result([role])),
        select_by_ids=AsyncMock(return_value=[role]),
    )
    perm_service.user_role_mapper = SimpleNamespace(
        select_list_by_user_id=AsyncMock(return_value=[SimpleNamespace(role_id=7)])
    )
    perm_service.role_menu_mapper = SimpleNamespace(
        select_list_by_role_ids=AsyncMock(return_value=[SimpleNamespace(menu_id=13)])
    )

    auth_service = AuthAdminAuthServiceImpl()
    auth_service.user_service = SimpleNamespace(get_user=AsyncMock(return_value=operator))
    auth_service.permission_service = perm_service
    auth_service.menu_service = menu_service

    # /simple-list 返回父分组(delegatable=False)与子按钮(delegatable=True)，无孤儿引用
    simple = await MenuController.get_menu_simple_list(menu_service, access)
    simple_by_id = {item.id: item for item in simple.data}
    assert set(simple_by_id) == {"10", "13"}
    assert simple_by_id["10"].kind == "group"
    assert simple_by_id["10"].delegatable is False
    assert simple_by_id["13"].parent_id == "10"
    assert simple_by_id["13"].delegatable is True

    # get-permission-info 认证树仍不下发空目录，权限码完整一致
    info = await auth_service.get_permission_info(operator.id)
    assert info.menus == []
    assert info.permissions == ["biz:stat:run"]

    # 停用态的 super_admin 角色在 _super 中不得放行
    owner_access = _make_access_policy("1", owner_user_id="1")
    perm_service.access_policy = owner_access
    disabled_super = SimpleNamespace(id=1, code="super_admin", status=StatusEnum.DISABLE.code)
    assert perm_service._super([disabled_super]) is False


@pytest.mark.asyncio(loop_scope="module")
async def test_mysql_effective_menu_cycle_exclusive_parent_and_super_admin_readonly(
    admin_client, system_app, system_database
):
    """真库核验：成环拒绝、禁用父项撤权、专属父下普通子项可见与动作一致、超管只读与旧版冲突。"""
    suffix = uuid4().hex[:8]
    async with asyncio.timeout(60):
        # 1. 创建两级目录，验证把父级挂到子级下会被拒绝
        parent_resp = (
            await admin_client.post(
                "/admin-api/system/permission/menu/create",
                json={
                    "name": f"父目录{suffix}",
                    "kind": "group",
                    "sort": 1,
                    "parentId": "0",
                    "path": f"/p-{suffix}",
                    "icon": "ep:folder",
                    "status": 1,
                    "visible": True,
                },
            )
        ).json()
        assert parent_resp["code"] == 0, parent_resp
        parent_id = parent_resp["data"]

        child_resp = (
            await admin_client.post(
                "/admin-api/system/permission/menu/create",
                json={
                    "name": f"子页面{suffix}",
                    "kind": "page",
                    "sort": 2,
                    "parentId": parent_id,
                    "path": f"c-{suffix}",
                    "icon": "ep:document",
                    "component": "system/user/index",
                    "componentName": "SystemUser",
                    "permission": f"biz:p{suffix}:view",
                    "status": 1,
                    "visible": True,
                },
            )
        ).json()
        assert child_resp["code"] == 0, child_resp
        child_id = child_resp["data"]

        cycle_resp = (
            await admin_client.put(
                "/admin-api/system/permission/menu/update",
                json={
                    "id": parent_id,
                    "name": f"父目录{suffix}",
                    "kind": "group",
                    "sort": 1,
                    "parentId": child_id,
                    "path": f"p-{suffix}",
                    "icon": "ep:folder",
                    "status": 1,
                    "visible": True,
                },
            )
        ).json()
        assert cycle_resp["code"] == ErrorCodeConstants.MENU_PARENT_ERROR.code, cycle_resp

        # 2. 在专属父菜单（菜单管理）下创建普通子页与普通动作
        with system_database[2].cursor() as cursor:
            cursor.execute(
                "SELECT id FROM system_menu WHERE component='system/menu/index' AND deleted=0 LIMIT 1"
            )
            exclusive_parent_id = str(cursor.fetchone()[0])

        ordinary_page_resp = (
            await admin_client.post(
                "/admin-api/system/permission/menu/create",
                json={
                    "name": f"普通子页{suffix}",
                    "kind": "page",
                    "sort": 3,
                    "parentId": exclusive_parent_id,
                    "path": f"sub-{suffix}",
                    "icon": "ep:document",
                    "component": "system/user/index",
                    "componentName": "SystemUser",
                    "permission": "system:user:query",
                    "status": 1,
                    "visible": True,
                },
            )
        ).json()
        assert ordinary_page_resp["code"] == 0, ordinary_page_resp
        ordinary_page_id = ordinary_page_resp["data"]

        ordinary_action_resp = (
            await admin_client.post(
                "/admin-api/system/permission/menu/create",
                json={
                    "name": f"普通子按钮{suffix}",
                    "kind": "action",
                    "sort": 4,
                    "parentId": ordinary_page_id,
                    "permission": f"biz:act{suffix}:run",
                    "status": 1,
                },
            )
        ).json()
        assert ordinary_action_resp["code"] == 0, ordinary_action_resp
        ordinary_action_id = ordinary_action_resp["data"]

        # 3. 创建普通角色与普通用户并授权（只授普通子页和按钮）
        role_resp = (
            await admin_client.post(
                "/admin-api/system/permission/role/create",
                json={"name": f"角色{suffix}", "code": f"role_{suffix}", "sort": 1},
            )
        ).json()
        assert role_resp["code"] == 0, role_resp
        role_id = role_resp["data"]

        role_assignment = (
            await admin_client.get(
                "/admin-api/system/permission/list-role-menus", params={"roleId": role_id}
            )
        ).json()["data"]
        rev = role_assignment["authorizationRevision"]

        assign_ok = (
            await admin_client.post(
                "/admin-api/system/permission/assign-role-menu",
                json={
                    "roleId": role_id,
                    "menuIds": [ordinary_page_id, ordinary_action_id],
                    "authorizationRevision": rev,
                },
            )
        ).json()
        assert assign_ok["code"] == 0, assign_ok

        # 旧版本再次提交必须返回冲突且不覆盖
        stale_resp = (
            await admin_client.post(
                "/admin-api/system/permission/assign-role-menu",
                json={"roleId": role_id, "menuIds": [], "authorizationRevision": rev},
            )
        ).json()
        assert stale_resp["code"] == GlobalErrorCodeConstants.CONFLICT.code, stale_resp

        reopened = (
            await admin_client.get(
                "/admin-api/system/permission/list-role-menus", params={"roleId": role_id}
            )
        ).json()["data"]
        assert set(reopened["menuIds"]) == {ordinary_page_id, ordinary_action_id}

        # 4. 超管目标角色只读拒绝
        with system_database[2].cursor() as cursor:
            cursor.execute("SELECT id FROM system_role WHERE code='super_admin' AND deleted=0")
            super_role_id = str(cursor.fetchone()[0])

        super_rev = (
            await admin_client.get(
                "/admin-api/system/permission/list-role-menus", params={"roleId": super_role_id}
            )
        ).json()["data"]["authorizationRevision"]
        super_menu_denied = (
            await admin_client.post(
                "/admin-api/system/permission/assign-role-menu",
                json={
                    "roleId": super_role_id,
                    "menuIds": [ordinary_page_id],
                    "authorizationRevision": super_rev,
                },
            )
        ).json()
        assert (
            super_menu_denied["code"]
            == ErrorCodeConstants.ROLE_CAN_NOT_UPDATE_SYSTEM_TYPE_ROLE.code
        )

        super_scope_denied = (
            await admin_client.post(
                "/admin-api/system/permission/assign-role-data-scope",
                json={
                    "roleId": super_role_id,
                    "dataScope": 1,
                    "authorizationRevision": super_rev,
                },
            )
        ).json()
        assert (
            super_scope_denied["code"]
            == ErrorCodeConstants.ROLE_CAN_NOT_UPDATE_SYSTEM_TYPE_ROLE.code
        )

        # 5. 创建普通用户绑定该角色，登录验证可见树、权限集合和实际路由权限一致
        username = f"usr{suffix}"
        password = f"Pass!{suffix}9"
        user_resp = (
            await admin_client.post(
                "/admin-api/system/user/create",
                json={"username": username, "nickname": f"员工{suffix}", "password": password},
            )
        ).json()
        assert user_resp["code"] == 0, user_resp
        user_id = user_resp["data"]

        user_role_rev = (
            await admin_client.get(
                "/admin-api/system/permission/list-user-roles", params={"userId": user_id}
            )
        ).json()["data"]["authorizationRevision"]
        assert (
            await admin_client.post(
                "/admin-api/system/permission/assign-user-role",
                json={
                    "userId": user_id,
                    "roleIds": [role_id],
                    "authorizationRevision": user_role_rev,
                },
            )
        ).json()["code"] == 0

        async with AsyncClient(
            transport=ASGITransport(app=system_app), base_url="http://test"
        ) as regular_client:
            login_resp = (
                await regular_client.post(
                    "/admin-api/system/auth/login",
                    json={"username": username, "password": password},
                )
            ).json()
            assert login_resp["code"] == 0, login_resp
            headers = {"Authorization": f"Bearer {login_resp['data']['accessToken']}"}

            perm_info = (
                await regular_client.get(
                    "/admin-api/system/auth/get-permission-info", headers=headers
                )
            ).json()["data"]
            assert "system:user:query" in perm_info["permissions"]
            assert f"biz:act{suffix}:run" in perm_info["permissions"]
            assert "system:permission:menu:query" not in perm_info["permissions"]

            def _find_node(nodes, target_id):
                for node in nodes:
                    if node["id"] == target_id:
                        return node
                    found = _find_node(node.get("children") or [], target_id)
                    if found is not None:
                        return found
                return None

            wrapped_parent = _find_node(perm_info["menus"], exclusive_parent_id)
            assert wrapped_parent is not None
            assert wrapped_parent["kind"] == "group"
            assert wrapped_parent["component"] == ""
            assert _find_node(wrapped_parent["children"], ordinary_page_id) is not None

            # 实际请求用户分页放行
            page_ok = (
                await regular_client.get(
                    "/admin-api/system/user/page",
                    params={"page": 1, "pageSize": 10},
                    headers=headers,
                )
            ).json()
            assert page_ok["code"] == 0, page_ok

            # 停用专属父菜单后，子页与权限在 get-permission-info 与直接接口调用中同步失效
            assert (
                await admin_client.put(
                    "/admin-api/system/permission/menu/update-status",
                    json={"id": exclusive_parent_id, "status": 0},
                )
            ).json()["code"] == 0
            try:
                disabled_info = (
                    await regular_client.get(
                        "/admin-api/system/auth/get-permission-info", headers=headers
                    )
                ).json()["data"]
                assert "system:user:query" not in disabled_info["permissions"]
                assert _find_node(disabled_info["menus"], ordinary_page_id) is None

                page_denied = (
                    await regular_client.get(
                        "/admin-api/system/user/page",
                        params={"page": 1, "pageSize": 10},
                        headers=headers,
                    )
                ).json()
                assert page_denied["code"] != 0, page_denied
            finally:
                await admin_client.put(
                    "/admin-api/system/permission/menu/update-status",
                    json={"id": exclusive_parent_id, "status": 1},
                )


@pytest.mark.unit
async def test_menu_titles_follow_request_language_without_changing_saved_names():
    service = MenuServiceImpl()
    service.translator = I18nStarter.initialize(
        ConfigFactory.build(
            I18nOptions,
            "i18n",
            resource_roots=[
                {"scope": module, "path": f"module_{module}/definitions/i18n", "required": True}
                for module in ("system", "infra", "member")
            ],
        ),
        base_dir=Path(__file__).resolve().parents[2] / "dushan-backend",
    )
    menus = [
        _make_menu(17, kind="group", name="系统管理", path="/system"),
        _make_menu(18, name="文件空间", component_name="InfraFile"),
        _make_menu(19, name="调整积分", kind="action", permission="member:user:update-point"),
        _make_menu(20, name="自定名称", component_name="SystemUser"),
        _make_menu(21, name="用户管理", component_name="SystemUser"),
        _make_menu(22, name="用户管理", component_name="CustomPage"),
    ]
    for menu in menus:
        menu.creator = "system"
    menus[4].creator = "42"
    service.menu_mapper = SimpleNamespace(
        select_list_by_req=AsyncMock(return_value=menus),
        select_by_id=AsyncMock(return_value=menus[1]),
        select_list=AsyncMock(return_value=menus),
    )
    service.access_policy = _make_access_policy("1")
    names = [menu.name for menu in menus]
    request = Request({"type": "http", "headers": [(b"accept-language", b"en-US,zh-CN;q=0.5")]})
    with RequestContext.bind(request, "en", None):
        rows = await service.get_menu_list_by_req()
        assert [row.name for row in rows] == [
            "System Management",
            "File Browser",
            "Adjust Points",
            *names[3:],
        ]
        assert (await service.get_menu(18)).name == "文件空间"
        menus[1].parent_id = 17
        tree = await service.filter_disable_menus([menus[1]])
        assert {row.name for row in tree} == {"File Browser", "System Management"}
    with RequestContext.bind(Request({"type": "http", "headers": []}), "zh", None):
        assert [row.name for row in await service.get_menu_list_by_req()] == names
    assert [menu.name for menu in menus] == names

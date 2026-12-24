from __future__ import annotations

import importlib.util
import os
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi.routing import APIRoute, _iter_routes_with_context
from pydantic import ValidationError

from fixtures.config_factory import ConfigFactory
from fixtures.resource_ownership import load_multidb_targets
from framework.common.enums import BuiltinTypeEnum, StatusEnum
from framework.common.exception import (
    ConfigurationException,
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.schemas.request import IdReqVO
from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_config.provider.config_provider import ConfigProvider
from framework.starter_data_permission.public import DataScope
from framework.starter_database.public import SessionProvider
from framework.starter_di.config.di_settings import DiSettings
from framework.starter_di.core.di_container import DiContainer
from framework.starter_di.public import ApplicationContext
from framework.starter_security.public import SecurityRealm, SecurityService
from framework.starter_web.routing.route_policy import RoutePolicy
from module_system.controller.admin.permission.menu_controller import MenuController
from module_system.controller.admin.permission.permission_controller import PermissionController
from module_system.controller.admin.permission.role_controller import RoleController
from module_system.controller.admin.permission.vo.permission.permission_assign_role_data_scope_req_vo import (
    PermissionAssignRoleDataScopeReqVO,
)
from module_system.controller.admin.permission.vo.permission.permission_assign_role_menu_req_vo import (
    PermissionAssignRoleMenuReqVO,
)
from module_system.controller.admin.permission.vo.permission.permission_assign_user_role_req_vo import (
    PermissionAssignUserRoleReqVO,
)
from module_system.dal.dataobject.permission.role_do import RoleDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.router import admin_router_main
from module_system.service.permission.authorization_revision_service_impl import (
    AuthorizationRevisionServiceImpl,
)
from module_system.service.permission.permission_service import PermissionService
from module_system.service.permission.permission_service_impl import PermissionServiceImpl
from module_system.service.permission.role_service import RoleService
from module_system.service.permission.role_service_impl import RoleServiceImpl
from module_system.service.permission.system_access_policy_service import (
    SystemAccessPolicyService,
)
from module_system.service.permission.system_access_policy_service_impl import (
    SystemAccessPolicyServiceImpl,
)


@lru_cache(maxsize=1)
def _load_multidb_business_cls():
    path = Path(__file__).resolve().parents[1] / "server" / "test_multidb_business.py"
    spec = importlib.util.spec_from_file_location("_dushan_multidb_business_fixture", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载多数据库共享夹具模块：{path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.TestMultidbBusiness


def _permission_routes():
    routes = {}
    for route, context in _iter_routes_with_context(admin_router_main.routes):
        if not isinstance(route, APIRoute):
            continue
        path = context.path if context else route.path
        for method in route.methods:
            routes[(method, path)] = getattr(route.endpoint, RoutePolicy.ATTRIBUTE)
    return routes


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        {"roleId": "10", "authorizationRevision": 1},
        {"roleId": "10", "menuIds": None, "authorizationRevision": 1},
        {"roleId": "10", "menuIds": "123", "authorizationRevision": 1},
        {"roleId": "10", "menuIds": ["1"]},
        {"roleId": "10", "menuIds": ["1"], "authorizationRevision": None},
        {"roleId": "10", "menuIds": ["1"], "authorizationRevision": -1},
        {"roleId": "10", "menuIds": ["1"], "authorizationRevision": True},
        {"roleId": "10", "menuIds": ["1"], "authorizationRevision": "1"},
    ],
)
def test_assign_role_menu_vo_requires_explicit_set_and_revision(payload):
    with pytest.raises(ValidationError):
        PermissionAssignRoleMenuReqVO.model_validate(payload)


@pytest.mark.unit
def test_assign_role_menu_vo_allows_explicit_empty_set_and_zero_revision():
    req = PermissionAssignRoleMenuReqVO.model_validate(
        {"roleId": "10", "menuIds": [], "authorizationRevision": 0}
    )
    assert req.role_id == 10
    assert req.menu_ids == set()
    assert req.authorization_revision == 0


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        {"userId": "20", "authorizationRevision": 1},
        {"userId": "20", "roleIds": None, "authorizationRevision": 1},
        {"userId": "20", "roleIds": "123", "authorizationRevision": 1},
        {"userId": "20", "roleIds": ["1"]},
        {"userId": "20", "roleIds": ["1"], "authorizationRevision": None},
        {"userId": "20", "roleIds": ["1"], "authorizationRevision": -1},
        {"userId": "20", "roleIds": ["1"], "authorizationRevision": False},
        {"userId": "20", "roleIds": ["1"], "authorizationRevision": "1"},
    ],
)
def test_assign_user_role_vo_requires_explicit_set_and_revision(payload):
    with pytest.raises(ValidationError):
        PermissionAssignUserRoleReqVO.model_validate(payload)


@pytest.mark.unit
def test_assign_user_role_vo_allows_explicit_empty_set_and_zero_revision():
    req = PermissionAssignUserRoleReqVO.model_validate(
        {"userId": "20", "roleIds": [], "authorizationRevision": 0}
    )
    assert req.user_id == 20
    assert req.role_ids == set()
    assert req.authorization_revision == 0


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        {"roleId": "10", "dataScope": DataScope.DEPT_CUSTOM.code, "authorizationRevision": 1},
        {
            "roleId": "10",
            "dataScope": DataScope.DEPT_CUSTOM.code,
            "dataScopeDeptIds": [],
            "authorizationRevision": 1,
        },
        {
            "roleId": "10",
            "dataScope": DataScope.DEPT_CUSTOM.code,
            "dataScopeDeptIds": None,
            "authorizationRevision": 1,
        },
        {
            "roleId": "10",
            "dataScope": DataScope.DEPT_CUSTOM.code,
            "dataScopeDeptIds": "123",
            "authorizationRevision": 1,
        },
        {"roleId": "10", "dataScope": "invalid", "authorizationRevision": 1},
        {"roleId": "10", "dataScope": DataScope.ALL.code},
        {"roleId": "10", "dataScope": DataScope.ALL.code, "authorizationRevision": True},
    ],
)
def test_assign_role_data_scope_vo_validates_enum_departments_and_revision(payload):
    with pytest.raises(ValidationError):
        PermissionAssignRoleDataScopeReqVO.model_validate(payload)


@pytest.mark.unit
def test_assign_role_data_scope_vo_accepts_non_custom_without_depts_and_custom_with_depts():
    non_custom = PermissionAssignRoleDataScopeReqVO.model_validate(
        {"roleId": "10", "dataScope": DataScope.SELF.code, "authorizationRevision": 0}
    )
    assert non_custom.data_scope_dept_ids is None
    assert non_custom.authorization_revision == 0

    custom = PermissionAssignRoleDataScopeReqVO.model_validate(
        {
            "roleId": "10",
            "dataScope": DataScope.DEPT_CUSTOM.code,
            "dataScopeDeptIds": ["100", "200"],
            "authorizationRevision": 3,
        }
    )
    assert custom.data_scope_dept_ids == {100, 200}
    assert custom.authorization_revision == 3


@pytest.mark.unit
async def test_menu_and_role_get_controllers_raise_not_found_instead_of_null():
    menu_service = SimpleNamespace(get_menu=AsyncMock(return_value=None))
    with pytest.raises(ServiceException) as menu_exc:
        await MenuController.get_menu(IdReqVO(id="99"), menu_service)
    assert menu_exc.value.error_code is ErrorCodeConstants.MENU_NOT_EXISTS

    role_service = RoleServiceImpl()
    role_service.revisions = SimpleNamespace(current=AsyncMock(return_value=4))
    role_service.role_mapper = SimpleNamespace(
        select_by_id_from_primary=AsyncMock(return_value=None)
    )
    with pytest.raises(ServiceException) as role_exc:
        await RoleController.get_role(IdReqVO(id="99"), role_service)
    assert role_exc.value.error_code is ErrorCodeConstants.ROLE_NOT_EXISTS

    existing_role = RoleDO(
        id=99,
        name="审计员",
        code="auditor",
        sort=1,
        status=StatusEnum.ENABLE.code,
        builtin=BuiltinTypeEnum.CUSTOM.code,
        data_scope=DataScope.DEPT_CUSTOM.code,
        data_scope_dept_ids=[10, 20],
        remark=None,
        create_time=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    role_service.role_mapper.select_by_id_from_primary = AsyncMock(return_value=existing_role)
    detail = await RoleController.get_role(IdReqVO(id="99"), role_service)
    assert detail.data.id == "99"
    assert detail.data.authorization_revision == 4
    assert detail.data.data_scope_dept_ids == ["10", "20"]


@pytest.mark.unit
async def test_permission_and_role_checks_reject_empty_or_blank_requirements():
    service = PermissionServiceImpl()
    for call in (
        service.has_any_permissions(1),
        service.has_any_permissions(1, ""),
        service.has_any_permissions(1, "   "),
        service.has_any_permission([], ""),
        service.has_any_roles(1),
        service.has_any_roles(1, ""),
        service.has_any_roles(1, "  "),
    ):
        with pytest.raises(ConfigurationException):
            await call


@pytest.mark.unit
def test_access_policy_removed_duplicate_menu_ids_interface():
    assert not hasattr(SystemAccessPolicyService, "menu_ids")
    assert not hasattr(SystemAccessPolicyServiceImpl, "menu_ids")


@pytest.mark.unit
def test_permission_read_and_write_routes_require_super_admin_account_realm():
    routes = _permission_routes()
    for method, path in (
        ("GET", "/admin-api/system/permission/list-role-menus"),
        ("GET", "/admin-api/system/permission/list-role-menus-by-ids"),
        ("GET", "/admin-api/system/permission/list-user-roles"),
        ("POST", "/admin-api/system/permission/assign-role-menu"),
        ("POST", "/admin-api/system/permission/assign-role-data-scope"),
        ("POST", "/admin-api/system/permission/assign-user-role"),
    ):
        policy = routes[(method, path)]
        assert policy.roles == ("super_admin",), (method, path)
        assert policy.realm is SecurityRealm.ACCOUNT, (method, path)


@pytest.mark.unit
async def test_role_menu_assignment_returns_stored_relations_for_disabled_role_with_consistent_revision():
    service = PermissionServiceImpl()
    disabled_role = SimpleNamespace(id=7, code="operator", status=StatusEnum.DISABLE.code)
    service.access_policy = SimpleNamespace(
        require_owner=Mock(),
        is_current_owner=Mock(return_value=False),
        delegatable_menu_ids=AsyncMock(return_value={10}),
    )
    # 首次读取中间并发推进一次版本，第二次读取前后一致返回最新基线版本 6。
    service.revisions = SimpleNamespace(current=AsyncMock(side_effect=[5, 6, 6, 6]))
    service.roles = SimpleNamespace(
        select_by_id_from_primary=AsyncMock(return_value=disabled_role),
        select_by_ids=AsyncMock(return_value=[disabled_role]),
    )
    service.role_menu_mapper = SimpleNamespace(
        select_list_by_role_id_from_primary=AsyncMock(
            return_value=[SimpleNamespace(menu_id=10), SimpleNamespace(menu_id=99)]
        ),
        select_list_by_role_ids=AsyncMock(
            return_value=[SimpleNamespace(menu_id=10), SimpleNamespace(menu_id=99)]
        ),
    )

    assignment = await service.get_role_menu_assignment(7)
    assert assignment.role_id == 7
    assert assignment.menu_ids == frozenset({10, 99})
    assert assignment.authorization_revision == 6
    # 运行期有效菜单查询仍过滤停用角色，与编辑回填的真实存储关系分离。
    assert await service.get_role_menu_list_by_role_ids({7}) == set()

    # 若连续并发变更无法稳定取得一致基线，直接报 409 冲突。
    service.revisions.current = AsyncMock(side_effect=[1, 2, 2, 3, 3, 4])
    with pytest.raises(ServiceException) as conflict:
        await service.get_role_menu_assignment(7)
    assert conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT


@pytest.mark.unit
async def test_user_role_assignment_requires_visible_target_and_blocks_stale_regrant(monkeypatch):
    state = {"revision": 5, "user_roles": {20: {101}}}

    @asynccontextmanager
    async def transaction(**kwargs):
        yield

    monkeypatch.setattr(
        ApplicationContext, "lookup", Mock(return_value=SimpleNamespace(transaction=transaction))
    )

    service = PermissionServiceImpl()
    service.access_policy = SimpleNamespace(
        require_owner=Mock(),
        is_owner=Mock(return_value=False),
    )
    service.revisions = SimpleNamespace(
        current=AsyncMock(side_effect=lambda: state["revision"]),
        lock_current=AsyncMock(side_effect=lambda: state["revision"]),
        advance=AsyncMock(side_effect=lambda: state.__setitem__("revision", state["revision"] + 1)),
    )
    visible_user = SimpleNamespace(id=20)
    service.users = SimpleNamespace(
        read_from_primary=AsyncMock(
            return_value=SimpleNamespace(scalar_one_or_none=lambda: visible_user)
        ),
        select_by_id=AsyncMock(return_value=visible_user),
    )
    roles_by_id = {
        101: SimpleNamespace(id=101, code="role_a"),
        102: SimpleNamespace(id=102, code="role_b"),
    }
    service.roles = SimpleNamespace(
        select_by_ids=AsyncMock(
            side_effect=lambda ids: [roles_by_id[i] for i in ids if i in roles_by_id]
        )
    )
    service.user_role_mapper = SimpleNamespace(
        select_list_by_user_id_from_primary=AsyncMock(
            side_effect=lambda uid: [SimpleNamespace(role_id=r) for r in state["user_roles"][uid]]
        ),
        select_list_by_user_id=AsyncMock(
            side_effect=lambda uid: [SimpleNamespace(role_id=r) for r in state["user_roles"][uid]]
        ),
        insert=AsyncMock(side_effect=lambda row: state["user_roles"][row.user_id].add(row.role_id)),
        delete_list_by_user_id_and_role_ids=AsyncMock(
            side_effect=lambda uid, removed: state["user_roles"][uid].difference_update(removed)
        ),
    )
    service.events = SimpleNamespace(invalidate_user_caches=AsyncMock())

    # 窗口一和窗口二同时读取同一基线版本 5，包含角色 101。
    win1 = await service.get_user_role_assignment(20)
    win2 = await service.get_user_role_assignment(20)
    assert win1.role_ids == frozenset({101})
    assert win1.authorization_revision == 5
    assert win2.authorization_revision == 5

    # 窗口二显式清空撤销角色 101，版本推进到 6。
    await service.assign_user_role(20, set(), win2.authorization_revision)
    assert state["user_roles"][20] == set()
    assert state["revision"] == 6

    # 窗口一沿用旧基线版本 5 提交 {101, 102}，锁内版本冲突被拒，零写入。
    service.user_role_mapper.insert.reset_mock()
    service.user_role_mapper.delete_list_by_user_id_and_role_ids.reset_mock()
    with pytest.raises(ServiceException) as conflict:
        await service.assign_user_role(20, {101, 102}, win1.authorization_revision)
    assert conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT
    assert state["user_roles"][20] == set()
    assert state["revision"] == 6
    service.user_role_mapper.insert.assert_not_awaited()
    service.user_role_mapper.delete_list_by_user_id_and_role_ids.assert_not_awaited()

    # 目标用户不可见或不存在时读取直接报 USER_NOT_EXISTS。
    service.users.read_from_primary = AsyncMock(
        return_value=SimpleNamespace(scalar_one_or_none=lambda: None)
    )
    with pytest.raises(ServiceException) as missing:
        await service.get_user_role_assignment(999)
    assert missing.value.error_code is ErrorCodeConstants.USER_NOT_EXISTS


@pytest.mark.unit
async def test_direct_service_rejects_invalid_collection_or_revision_before_locking(monkeypatch):
    @asynccontextmanager
    async def transaction(**kwargs):
        yield

    monkeypatch.setattr(
        ApplicationContext, "lookup", Mock(return_value=SimpleNamespace(transaction=transaction))
    )
    service = PermissionServiceImpl()
    service.access_policy = SimpleNamespace(require_owner=Mock())
    service.revisions = SimpleNamespace(lock_current=AsyncMock())

    with pytest.raises(IllegalArgumentException):
        await service.assign_role_menu(1, None, 1)
    with pytest.raises(IllegalArgumentException):
        await service.assign_role_menu(1, {2}, -1)
    with pytest.raises(IllegalArgumentException):
        await service.assign_role_menu(1, {2}, True)
    with pytest.raises(IllegalArgumentException):
        await service.assign_role_menu(1, {True}, 1)
    with pytest.raises(IllegalArgumentException):
        await service.assign_role_menu(1, {0}, 1)
    with pytest.raises(IllegalArgumentException):
        await service.assign_user_role(1, None, 1)
    with pytest.raises(IllegalArgumentException):
        await service.assign_user_role(1, {-1}, 1)
    with pytest.raises(IllegalArgumentException):
        await service.assign_role_data_scope(
            SimpleNamespace(
                role_id=1,
                data_scope=DataScope.DEPT_CUSTOM.code,
                data_scope_dept_ids=set(),
                authorization_revision=1,
            )
        )
    with pytest.raises(IllegalArgumentException):
        await service.assign_role_data_scope(
            SimpleNamespace(
                role_id=1,
                data_scope=DataScope.DEPT_CUSTOM.code,
                data_scope_dept_ids="123",
                authorization_revision=1,
            )
        )
    with pytest.raises(IllegalArgumentException):
        await service.assign_role_data_scope(
            SimpleNamespace(
                role_id=1,
                data_scope=DataScope.DEPT_CUSTOM.code,
                data_scope_dept_ids={True},
                authorization_revision=1,
            )
        )
    service.revisions.lock_current.assert_not_awaited()


@pytest.mark.unit
async def test_assign_role_data_scope_rejects_stale_revision_with_zero_writes(monkeypatch):
    @asynccontextmanager
    async def transaction(**kwargs):
        yield

    monkeypatch.setattr(
        ApplicationContext, "lookup", Mock(return_value=SimpleNamespace(transaction=transaction))
    )
    service = PermissionServiceImpl()
    service.access_policy = SimpleNamespace(require_owner=Mock())
    service.revisions = SimpleNamespace(lock_current=AsyncMock(return_value=9), advance=AsyncMock())
    service.roles = SimpleNamespace(select_by_id_for_update=AsyncMock(), update_by_id=AsyncMock())
    service.events = SimpleNamespace(invalidate_role_caches=AsyncMock())

    req = PermissionAssignRoleDataScopeReqVO.model_validate(
        {"roleId": "7", "dataScope": DataScope.SELF.code, "authorizationRevision": 8}
    )
    with pytest.raises(ServiceException) as conflict:
        await service.assign_role_data_scope(req)

    assert conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT
    service.roles.select_by_id_for_update.assert_not_awaited()
    service.roles.update_by_id.assert_not_awaited()
    service.revisions.advance.assert_not_awaited()
    service.events.invalidate_role_caches.assert_not_awaited()


@pytest.mark.unit
async def test_authorization_revision_service_reads_zero_and_rejects_missing_row():
    svc = AuthorizationRevisionServiceImpl()

    @asynccontextmanager
    async def read_zero(**kwargs):
        yield SimpleNamespace(
            execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: 0))
        )

    @asynccontextmanager
    async def read_missing(**kwargs):
        yield SimpleNamespace(
            execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: None))
        )

    svc.database = SimpleNamespace(read_session=read_zero, transaction=read_zero)
    assert await svc.current() == 0
    assert await svc.lock_current() == 0

    svc.database = SimpleNamespace(read_session=read_missing, transaction=read_missing)
    with pytest.raises(ValueError, match="缺少系统授权版本初始行"):
        await svc.current()
    with pytest.raises(ValueError, match="缺少系统授权版本初始行"):
        await svc.lock_current()


@pytest.mark.unit
async def test_permission_controller_serializes_sorted_assignment_and_revision():
    service = SimpleNamespace(
        get_role_menu_assignment=AsyncMock(
            return_value=SimpleNamespace(
                role_id=7, menu_ids=frozenset({30, 10, 20}), authorization_revision=4
            )
        ),
        get_user_role_assignment=AsyncMock(
            return_value=SimpleNamespace(
                user_id=8, role_ids=frozenset({50, 40}), authorization_revision=4
            )
        ),
    )
    role_resp = await PermissionController.get_role_menu_list(SimpleNamespace(role_id=7), service)
    assert role_resp.data.to_response() == {
        "roleId": "7",
        "menuIds": ["10", "20", "30"],
        "authorizationRevision": 4,
    }
    user_resp = await PermissionController.list_admin_roles(SimpleNamespace(user_id=8), service)
    assert user_resp.data.to_response() == {
        "userId": "8",
        "roleIds": ["40", "50"],
        "authorizationRevision": 4,
    }


async def _run_two_window_and_contract_checks(client, app):
    """在真实数据库上验证 HTTP 与直接服务的全集必填、停用角色回读与双窗口并发冲突零写。"""
    suffix = uuid4().hex[:8]
    user_resp = (
        await client.post(
            "/admin-api/system/user/create",
            json={
                "username": f"perm{suffix}",
                "nickname": "PermCheck",
                "password": "PermCheck123!",
            },
        )
    ).json()
    assert user_resp["code"] == 0, user_resp
    user_id = user_resp["data"]

    role_a = (
        await client.post(
            "/admin-api/system/permission/role/create",
            json={"name": f"RoleA{suffix}", "code": f"role_a_{suffix}", "sort": 1},
        )
    ).json()["data"]
    role_b = (
        await client.post(
            "/admin-api/system/permission/role/create",
            json={"name": f"RoleB{suffix}", "code": f"role_b_{suffix}", "sort": 2},
        )
    ).json()["data"]

    # 1. 漏传集合或基线版本均被入口拒绝，零写入。
    base_user_roles = (
        await client.get("/admin-api/system/permission/list-user-roles", params={"userId": user_id})
    ).json()
    assert base_user_roles["code"] == 0, base_user_roles
    rev = base_user_roles["data"]["authorizationRevision"]
    assert base_user_roles["data"]["roleIds"] == []

    missing_roles = (
        await client.post(
            "/admin-api/system/permission/assign-user-role",
            json={"userId": user_id, "authorizationRevision": rev},
        )
    ).json()
    assert missing_roles["code"] != 0
    missing_rev = (
        await client.post(
            "/admin-api/system/permission/assign-user-role",
            json={"userId": user_id, "roleIds": [role_a]},
        )
    ).json()
    assert missing_rev["code"] != 0

    # 先授予角色 A。
    grant_a = (
        await client.post(
            "/admin-api/system/permission/assign-user-role",
            json={"userId": user_id, "roleIds": [role_a], "authorizationRevision": rev},
        )
    ).json()
    assert grant_a["code"] == 0, grant_a

    # 2. 双窗口读取同一基线：窗口二显式清空撤销角色 A，窗口一用旧基线提交 [A, B] 冲突零写。
    win1 = (
        await client.get("/admin-api/system/permission/list-user-roles", params={"userId": user_id})
    ).json()["data"]
    win2 = (
        await client.get("/admin-api/system/permission/list-user-roles", params={"userId": user_id})
    ).json()["data"]
    assert win1 == win2
    assert win1["roleIds"] == [role_a]

    revoke_resp = (
        await client.post(
            "/admin-api/system/permission/assign-user-role",
            json={
                "userId": user_id,
                "roleIds": [],
                "authorizationRevision": win2["authorizationRevision"],
            },
        )
    ).json()
    assert revoke_resp["code"] == 0, revoke_resp

    stale_submit = (
        await client.post(
            "/admin-api/system/permission/assign-user-role",
            json={
                "userId": user_id,
                "roleIds": [role_a, role_b],
                "authorizationRevision": win1["authorizationRevision"],
            },
        )
    ).json()
    assert stale_submit["code"] == GlobalErrorCodeConstants.CONFLICT.code, stale_submit

    after_conflict = (
        await client.get("/admin-api/system/permission/list-user-roles", params={"userId": user_id})
    ).json()["data"]
    assert after_conflict["roleIds"] == []
    assert after_conflict["authorizationRevision"] == win2["authorizationRevision"] + 1

    # 3. 角色菜单：先赋可委派菜单，再停用角色仍读回真实关系；双窗口撤销后再提交旧页冲突零写。
    simple_menus = (await client.get("/admin-api/system/permission/menu/simple-list")).json()
    assert simple_menus["code"] == 0, simple_menus
    delegatable_ids = [item["id"] for item in simple_menus["data"] if item["delegatable"]][:2]
    assert len(delegatable_ids) == 2

    role_menu_base = (
        await client.get("/admin-api/system/permission/list-role-menus", params={"roleId": role_a})
    ).json()["data"]
    assert role_menu_base["menuIds"] == []
    set_menus = (
        await client.post(
            "/admin-api/system/permission/assign-role-menu",
            json={
                "roleId": role_a,
                "menuIds": [delegatable_ids[0]],
                "authorizationRevision": role_menu_base["authorizationRevision"],
            },
        )
    ).json()
    assert set_menus["code"] == 0, set_menus

    disable_role = (
        await client.put(
            "/admin-api/system/permission/role/update-status",
            json={"id": role_a, "status": StatusEnum.DISABLE.code},
        )
    ).json()
    assert disable_role["code"] == 0, disable_role

    disabled_read = (
        await client.get("/admin-api/system/permission/list-role-menus", params={"roleId": role_a})
    ).json()["data"]
    assert disabled_read["menuIds"] == [delegatable_ids[0]]

    # 双窗口撤销角色菜单后旧页提交冲突零写。
    clear_menus = (
        await client.post(
            "/admin-api/system/permission/assign-role-menu",
            json={
                "roleId": role_a,
                "menuIds": [],
                "authorizationRevision": disabled_read["authorizationRevision"],
            },
        )
    ).json()
    assert clear_menus["code"] == 0, clear_menus

    stale_menu_submit = (
        await client.post(
            "/admin-api/system/permission/assign-role-menu",
            json={
                "roleId": role_a,
                "menuIds": delegatable_ids,
                "authorizationRevision": disabled_read["authorizationRevision"],
            },
        )
    ).json()
    assert stale_menu_submit["code"] == GlobalErrorCodeConstants.CONFLICT.code, stale_menu_submit

    after_menu_conflict = (
        await client.get("/admin-api/system/permission/list-role-menus", params={"roleId": role_a})
    ).json()["data"]
    assert after_menu_conflict["menuIds"] == []

    # 4. 数据权限双窗口冲突零写。
    role_detail_1 = (
        await client.get("/admin-api/system/permission/role/get", params={"id": role_b})
    ).json()["data"]
    role_detail_2 = (
        await client.get("/admin-api/system/permission/role/get", params={"id": role_b})
    ).json()["data"]
    assert role_detail_1["authorizationRevision"] == role_detail_2["authorizationRevision"]

    update_scope = (
        await client.post(
            "/admin-api/system/permission/assign-role-data-scope",
            json={
                "roleId": role_b,
                "dataScope": DataScope.SELF.code,
                "authorizationRevision": role_detail_2["authorizationRevision"],
            },
        )
    ).json()
    assert update_scope["code"] == 0, update_scope

    stale_scope = (
        await client.post(
            "/admin-api/system/permission/assign-role-data-scope",
            json={
                "roleId": role_b,
                "dataScope": DataScope.ALL.code,
                "authorizationRevision": role_detail_1["authorizationRevision"],
            },
        )
    ).json()
    assert stale_scope["code"] == GlobalErrorCodeConstants.CONFLICT.code, stale_scope

    role_detail_after = (
        await client.get("/admin-api/system/permission/role/get", params={"id": role_b})
    ).json()["data"]
    assert role_detail_after["dataScope"] == DataScope.SELF.code

    # 5. 同步核直接服务：绕过 HTTP 直接调 PermissionService / RoleService 仍强制基版校验与零写。
    application = app.state.application_context
    database = app.state.database
    token = client.headers["Authorization"].removeprefix("Bearer ")
    policy = RoutePolicy(roles=("super_admin",), realm=SecurityRealm.ACCOUNT)
    with application.execution(), database.scope():
        security_service = application.container.get(SecurityService)
        permission_service = application.container.get(PermissionService)
        role_service = application.container.get(RoleService)
        async with security_service.authorized(token, policy):
            before_direct = await permission_service.get_role_menu_assignment(int(role_a))
            assert before_direct.menu_ids == frozenset()

            with pytest.raises(ServiceException) as direct_menu_conflict:
                await permission_service.assign_role_menu(
                    int(role_a),
                    {int(delegatable_ids[0])},
                    disabled_read["authorizationRevision"],
                )
            assert direct_menu_conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT
            reloaded_menus = await permission_service.get_role_menu_assignment(int(role_a))
            assert reloaded_menus.menu_ids == frozenset()
            assert reloaded_menus.authorization_revision == before_direct.authorization_revision

            with pytest.raises(ServiceException) as direct_user_conflict:
                await permission_service.assign_user_role(
                    int(user_id),
                    {int(role_a), int(role_b)},
                    win1["authorizationRevision"],
                )
            assert direct_user_conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT
            reloaded_roles = await permission_service.get_user_role_assignment(int(user_id))
            assert reloaded_roles.role_ids == frozenset()
            assert reloaded_roles.authorization_revision == before_direct.authorization_revision

            with pytest.raises(ServiceException) as direct_scope_conflict:
                await permission_service.assign_role_data_scope(
                    PermissionAssignRoleDataScopeReqVO.model_validate(
                        {
                            "roleId": role_b,
                            "dataScope": DataScope.ALL.code,
                            "authorizationRevision": role_detail_1["authorizationRevision"],
                        }
                    )
                )
            assert direct_scope_conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT
            reloaded_role, reloaded_rev = await role_service.get_role_with_revision(int(role_b))
            assert reloaded_role.data_scope == DataScope.SELF.code
            assert reloaded_rev == before_direct.authorization_revision


@pytest.mark.unit
async def test_two_window_helper_resolves_services_inside_application_execution(config_dir):
    """离线通过真实 ApplicationContext 与 DiContainer 执行双窗口并发辅助校验，验证 DI 作用域解析与全部断言可达。"""
    state = {
        "next_id": 1000,
        "revision": 1,
        "users": {},
        "roles": {},
        "user_roles": {},
        "role_menus": {},
        "menus": {
            101: SimpleNamespace(id=101, delegatable=True),
            102: SimpleNamespace(id=102, delegatable=True),
            103: SimpleNamespace(id=103, delegatable=False),
        },
        "authorized": False,
        "in_scope": False,
        "in_http_request": False,
        "direct_service_auth_calls": 0,
    }

    class _StubSessionProvider(SessionProvider):
        def __init__(self):
            pass

        @contextmanager
        def scope(self):
            previous = state["in_scope"]
            state["in_scope"] = True
            try:
                yield
            finally:
                state["in_scope"] = previous

        @asynccontextmanager
        async def transaction(self, **kwargs):
            assert state["in_scope"], "事务必须在数据库作用域内执行"
            yield

    class _StubSecurityService(SecurityService):
        def __init__(self):
            pass

        @asynccontextmanager
        async def authorized(self, token: str, policy: RoutePolicy, **kwargs):
            assert token == "owner-token"
            assert policy.roles == ("super_admin",)
            assert policy.realm is SecurityRealm.ACCOUNT
            if not state["in_http_request"]:
                state["direct_service_auth_calls"] += 1
            previous = state["authorized"]
            state["authorized"] = True
            try:
                yield SimpleNamespace(account_id="10100000010001")
            finally:
                state["authorized"] = previous

    def require_owner():
        assert state["authorized"], "直接服务必须在已认证的所有者上下文中执行"

    revisions = SimpleNamespace(
        current=AsyncMock(side_effect=lambda: state["revision"]),
        lock_current=AsyncMock(side_effect=lambda: state["revision"]),
        advance=AsyncMock(side_effect=lambda: state.__setitem__("revision", state["revision"] + 1)),
    )

    def _get_role(role_id: int):
        return state["roles"].get(role_id)

    def _update_role(role: RoleDO):
        target = state["roles"][role.id]
        if role.data_scope is not None:
            target.data_scope = role.data_scope
        if role.data_scope_dept_ids is not None:
            target.data_scope_dept_ids = list(role.data_scope_dept_ids)

    roles_mapper = SimpleNamespace(
        select_by_id_from_primary=AsyncMock(side_effect=_get_role),
        select_by_id_for_update=AsyncMock(side_effect=_get_role),
        select_by_ids=AsyncMock(
            side_effect=lambda ids: [state["roles"][i] for i in ids if i in state["roles"]]
        ),
        update_by_id=AsyncMock(side_effect=_update_role),
    )

    permission_service = PermissionServiceImpl()
    permission_service.access_policy = SimpleNamespace(
        require_owner=Mock(side_effect=require_owner),
        is_owner=Mock(return_value=False),
        is_delegatable_menu=Mock(side_effect=lambda menu: menu.delegatable),
        delegatable_menu_ids=AsyncMock(
            side_effect=lambda: {mid for mid, menu in state["menus"].items() if menu.delegatable}
        ),
    )
    permission_service.revisions = revisions
    permission_service.roles = roles_mapper
    permission_service.menus = SimpleNamespace(
        select_by_ids=AsyncMock(
            side_effect=lambda ids: [state["menus"][mid] for mid in ids if mid in state["menus"]]
        )
    )
    permission_service.departments = SimpleNamespace(select_by_ids=AsyncMock(return_value=[]))
    permission_service.users = SimpleNamespace(
        read_from_primary=AsyncMock(
            side_effect=lambda stmt: SimpleNamespace(
                scalar_one_or_none=lambda: state["users"].get(
                    next(iter(stmt.compile().params.values()))
                )
            )
        ),
        select_by_id=AsyncMock(side_effect=lambda uid: state["users"].get(uid)),
    )
    permission_service.user_role_mapper = SimpleNamespace(
        select_list_by_user_id_from_primary=AsyncMock(
            side_effect=lambda uid: [
                SimpleNamespace(role_id=rid) for rid in sorted(state["user_roles"][uid])
            ]
        ),
        select_list_by_user_id=AsyncMock(
            side_effect=lambda uid: [
                SimpleNamespace(role_id=rid) for rid in sorted(state["user_roles"][uid])
            ]
        ),
        insert=AsyncMock(side_effect=lambda row: state["user_roles"][row.user_id].add(row.role_id)),
        delete_list_by_user_id_and_role_ids=AsyncMock(
            side_effect=lambda uid, removed: state["user_roles"][uid].difference_update(removed)
        ),
    )
    permission_service.role_menu_mapper = SimpleNamespace(
        select_list_by_role_id_from_primary=AsyncMock(
            side_effect=lambda rid: [
                SimpleNamespace(menu_id=mid) for mid in sorted(state["role_menus"][rid])
            ]
        ),
        select_list_by_role_id=AsyncMock(
            side_effect=lambda rid: [
                SimpleNamespace(menu_id=mid) for mid in sorted(state["role_menus"][rid])
            ]
        ),
        sync_menu_ids=AsyncMock(
            side_effect=lambda rid, _current, target: state["role_menus"].__setitem__(
                rid, set(target)
            )
        ),
        insert_batch=AsyncMock(
            side_effect=lambda rows: [
                state["role_menus"][row.role_id].add(row.menu_id) for row in rows
            ]
        ),
        delete_list_by_role_id_and_menu_ids=AsyncMock(
            side_effect=lambda rid, removed: state["role_menus"][rid].difference_update(removed)
        ),
    )
    permission_service.events = SimpleNamespace(
        invalidate_user_caches=AsyncMock(),
        invalidate_role_caches=AsyncMock(),
        invalidate_all=AsyncMock(),
    )

    role_service = RoleServiceImpl()
    role_service.revisions = revisions
    role_service.role_mapper = roles_mapper

    session_provider = _StubSessionProvider()
    security_service = _StubSecurityService()
    provider = ConfigProvider(BootstrapConfigProvider.load(config_dir(), environ={}), [])
    application = ApplicationContext(
        DiContainer(
            (),
            configuration=provider,
            settings=ConfigFactory.build(DiSettings, "di"),
            enabled_modules=frozenset(),
            instances={
                SecurityService: security_service,
                PermissionService: permission_service,
                RoleService: role_service,
                SessionProvider: session_provider,
            },
        )
    )
    await application.startup()
    application.mark_ready()

    def _response(payload: dict):
        return SimpleNamespace(json=lambda: payload)

    class _OfflineHttpClient:
        headers = {"Authorization": "Bearer owner-token"}

        async def _in_request(self, callback):
            with application.execution(), session_provider.scope():
                state["in_http_request"] = True
                try:
                    async with security_service.authorized(
                        "owner-token",
                        RoutePolicy(roles=("super_admin",), realm=SecurityRealm.ACCOUNT),
                    ):
                        try:
                            return _response(await callback())
                        except ValidationError as exc:
                            return _response({"code": 400, "msg": str(exc), "data": None})
                        except ServiceException as exc:
                            return _response(
                                {"code": exc.error_code.code, "msg": exc.msg, "data": None}
                            )
                finally:
                    state["in_http_request"] = False

        async def get(self, path: str, *, params=None):
            params = params or {}

            async def handle():
                if path == "/admin-api/system/permission/list-user-roles":
                    resp = await PermissionController.list_admin_roles(
                        SimpleNamespace(user_id=int(params["userId"])), permission_service
                    )
                    return {"code": 0, "data": resp.data.to_response()}
                if path == "/admin-api/system/permission/list-role-menus":
                    resp = await PermissionController.get_role_menu_list(
                        SimpleNamespace(role_id=int(params["roleId"])), permission_service
                    )
                    return {"code": 0, "data": resp.data.to_response()}
                if path == "/admin-api/system/permission/menu/simple-list":
                    return {
                        "code": 0,
                        "data": [
                            {"id": str(mid), "delegatable": menu.delegatable}
                            for mid, menu in state["menus"].items()
                        ],
                    }
                if path == "/admin-api/system/permission/role/get":
                    resp = await RoleController.get_role(
                        IdReqVO(id=str(params["id"])), role_service
                    )
                    return {"code": 0, "data": resp.data.to_response()}
                raise AssertionError(f"未预期 GET 路径：{path}")

            return await self._in_request(handle)

        async def post(self, path: str, *, json=None):
            payload = json or {}

            async def handle():
                if path == "/admin-api/system/user/create":
                    state["next_id"] += 1
                    uid = state["next_id"]
                    state["users"][uid] = SimpleNamespace(id=uid, username=payload["username"])
                    state["user_roles"][uid] = set()
                    return {"code": 0, "data": str(uid)}
                if path == "/admin-api/system/permission/role/create":
                    state["next_id"] += 1
                    rid = state["next_id"]
                    state["roles"][rid] = RoleDO(
                        id=rid,
                        name=payload["name"],
                        code=payload["code"],
                        sort=payload["sort"],
                        status=StatusEnum.ENABLE.code,
                        builtin=BuiltinTypeEnum.CUSTOM.code,
                        data_scope=DataScope.ALL.code,
                        data_scope_dept_ids=[],
                        remark=None,
                        create_time=datetime(2026, 1, 1, tzinfo=timezone.utc),
                    )
                    state["role_menus"][rid] = set()
                    return {"code": 0, "data": str(rid)}
                if path == "/admin-api/system/permission/assign-user-role":
                    req = PermissionAssignUserRoleReqVO.model_validate(payload)
                    await permission_service.assign_user_role(
                        req.user_id, req.role_ids, req.authorization_revision
                    )
                    return {"code": 0, "data": True}
                if path == "/admin-api/system/permission/assign-role-menu":
                    req = PermissionAssignRoleMenuReqVO.model_validate(payload)
                    await permission_service.assign_role_menu(
                        req.role_id, req.menu_ids, req.authorization_revision
                    )
                    return {"code": 0, "data": True}
                if path == "/admin-api/system/permission/assign-role-data-scope":
                    req = PermissionAssignRoleDataScopeReqVO.model_validate(payload)
                    await permission_service.assign_role_data_scope(req)
                    return {"code": 0, "data": True}
                raise AssertionError(f"未预期 POST 路径：{path}")

            return await self._in_request(handle)

        async def put(self, path: str, *, json=None):
            payload = json or {}

            async def handle():
                if path == "/admin-api/system/permission/role/update-status":
                    state["roles"][int(payload["id"])].status = payload["status"]
                    state["revision"] += 1
                    return {"code": 0, "data": True}
                raise AssertionError(f"未预期 PUT 路径：{path}")

            return await self._in_request(handle)

    offline_app = SimpleNamespace(
        state=SimpleNamespace(application_context=application, database=session_provider)
    )
    try:
        await _run_two_window_and_contract_checks(_OfflineHttpClient(), offline_app)
        # 确认第 5 步直接服务校验分支确已进入并执行完毕。
        assert state["direct_service_auth_calls"] == 1
    finally:
        await application.shutdown()
        provider.close()


@pytest.mark.asyncio(loop_scope="module")
async def test_mysql_two_window_revocation_and_stale_submit_conflict(admin_client, system_app):
    await _run_two_window_and_contract_checks(admin_client, system_app)


_TARGETS_PATH = (
    os.environ["DUSHAN_BUSINESS_DATABASE_TARGETS"]
    if "DUSHAN_BUSINESS_DATABASE_TARGETS" in os.environ
    else None
)
_CONCURRENCY_TARGETS = (
    [row for row in load_multidb_targets(_TARGETS_PATH) if row["name"] in {"mysql", "postgresql"}]
    if _TARGETS_PATH is not None
    else [{"name": "unconfigured", "url": ""}]
)


@pytest.mark.asyncio(loop_scope="class")
class TestPermissionMultidbConcurrency:
    """复用共享归属夹具在真实 MySQL 与 PostgreSQL 上验证双窗口授权冲突零写。"""

    __test__ = bool(_CONCURRENCY_TARGETS)

    @pytest_asyncio.fixture(
        scope="class",
        loop_scope="class",
        params=_CONCURRENCY_TARGETS,
        ids=[row["name"] for row in _CONCURRENCY_TARGETS],
    )
    @classmethod
    async def concurrency_database(cls, request, tmp_path_factory):
        multidb = _load_multidb_business_cls()
        async with multidb._business_database(request, tmp_path_factory) as database:
            yield database

    @pytest_asyncio.fixture(scope="class", loop_scope="class")
    @classmethod
    async def concurrency_app(cls, concurrency_database, tmp_path_factory):
        multidb = _load_multidb_business_cls()
        async with multidb._business_app(concurrency_database, tmp_path_factory) as app:
            yield app

    @pytest_asyncio.fixture(scope="class", loop_scope="class")
    @classmethod
    async def concurrency_client(cls, concurrency_app):
        multidb = _load_multidb_business_cls()
        async with multidb._business_client(concurrency_app) as client:
            yield client

    async def test_two_window_revocation_conflict_zero_writes(
        self, concurrency_client, concurrency_app
    ):
        await _run_two_window_and_contract_checks(concurrency_client, concurrency_app)

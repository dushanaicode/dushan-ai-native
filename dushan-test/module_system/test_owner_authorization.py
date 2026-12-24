from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from framework.starter_security.public import SecurityErrorCodes, SecurityException, SecurityRealm
from module_system.service.permission.permission_service_impl import PermissionServiceImpl
from module_system.service.permission.system_access_policy_service_impl import (
    SystemAccessPolicyServiceImpl,
)

ASSIGN_PERMISSIONS = {
    "system:permission:assign-role-menu",
    "system:permission:assign-role-data-scope",
    "system:permission:assign-user-role",
}

pytestmark = pytest.mark.asyncio(loop_scope="module")


async def created(client, path, data):
    result = (await client.post("/admin-api/system/" + path, json=data)).json()
    assert result["code"] == 0, result
    return result["data"]


async def signed_in(app, username, password):
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
    result = (
        await client.post(
            "/admin-api/system/auth/login",
            json={"username": username, "password": password},
            headers={"Origin": "http://testserver"},
        )
    ).json()
    assert result["code"] == 0, result
    client.headers["Authorization"] = "Bearer " + result["data"]["accessToken"]
    return client


async def test_owner_permissions_are_explicit_and_owner_cannot_be_disabled(
    admin_client,
):
    response = (await admin_client.get("/admin-api/system/auth/get-permission-info")).json()
    assert response["code"] == 0, response
    assert "super_admin" in response["data"]["roles"]
    assert ASSIGN_PERMISSIONS.issubset(response["data"]["permissions"])
    assert "system:permission:menu:create" in response["data"]["permissions"]
    assert (
        await admin_client.put(
            "/admin-api/system/user/update-status", json={"id": "10100000010001", "status": 0}
        )
    ).json()["code"] != 0
    assert (
        await admin_client.delete("/admin-api/system/user/delete", params={"id": "10100000010001"})
    ).json()["code"] != 0
    simple = (await admin_client.get("/admin-api/system/permission/menu/simple-list")).json()
    assert simple["code"] == 0, simple
    delegatable_by_id = {item["id"]: item["delegatable"] for item in simple["data"]}
    assert delegatable_by_id["10000000000102"] is True
    assert delegatable_by_id["10000000000301"] is False
    for menu_id in ("10000000000207", "10000000000208", "10000000000209"):
        assert delegatable_by_id[menu_id] is False


async def test_legacy_super_role_binding_does_not_make_another_owner(
    admin_client, system_app, system_database
):
    username = "nonowner" + uuid4().hex[:8]
    user_id = await created(
        admin_client,
        "user/create",
        {"username": username, "nickname": "NotOwner", "password": "NotOwner123!"},
    )
    with system_database[2].cursor() as cursor:
        cursor.execute("SELECT id FROM system_role WHERE code='super_admin' AND deleted=0")
        root_role = cursor.fetchone()[0]
        cursor.execute(
            "INSERT INTO system_user_role (id,user_id,role_id,creator,updater,create_time,update_time,deleted) VALUES (%s,%s,%s,'test','test',NOW(),NOW(),0)",
            (900000000000000111, user_id, root_role),
        )
    client = await signed_in(system_app, username, "NotOwner123!")
    try:
        info = (await client.get("/admin-api/system/auth/get-permission-info")).json()
        assert info["code"] == 0, info
        assert "super_admin" not in info["data"]["roles"]
        assert "*:*:*" not in info["data"]["permissions"]
        denied = (
            await client.get(
                "/admin-api/system/permission/menu/list", params={"page": 1, "pageSize": 20}
            )
        ).json()
        assert denied["code"] == SecurityErrorCodes.DENIED.code
    finally:
        await client.aclose()


async def test_role_grants_cannot_delegate_owner_actions(admin_client, system_app, system_database):
    suffix = uuid4().hex[:8]
    username = "limited" + suffix
    user_id = await created(
        admin_client,
        "user/create",
        {"username": username, "nickname": "Operator", "password": "Operator123!"},
    )
    role_id = await created(
        admin_client,
        "permission/role/create",
        {"name": "Operator" + suffix, "code": "operator" + suffix, "sort": 1},
    )
    initial_roles = (
        await admin_client.get(
            "/admin-api/system/permission/list-user-roles", params={"userId": user_id}
        )
    ).json()
    assert initial_roles["code"] == 0, initial_roles
    await created(
        admin_client,
        "permission/assign-user-role",
        {
            "userId": user_id,
            "roleIds": [role_id],
            "authorizationRevision": initial_roles["data"]["authorizationRevision"],
        },
    )
    with system_database[2].cursor() as cursor:
        cursor.execute("SELECT id, permission, parent_id FROM system_menu WHERE deleted=0")
        rows = cursor.fetchall()
        menus = {permission: key for key, permission, _ in rows if permission}
        parents = {key: parent for key, _, parent in rows}
        granted = set()
        for code in ASSIGN_PERMISSIONS | {"system:user:query"}:
            current = menus[code]
            while current:
                granted.add(current)
                current = parents[current]
        # 直接插入越权关系，验证登录后的菜单过滤和写入授权。
        cursor.executemany(
            "INSERT INTO system_role_menu (id,role_id,menu_id,creator,updater,create_time,update_time,deleted) "
            "VALUES (%s,%s,%s,'test','test',NOW(),NOW(),0)",
            [
                (900000000000000112 + index, role_id, key)
                for index, key in enumerate(sorted(granted))
            ],
        )
    client = await signed_in(system_app, username, "Operator123!")
    try:
        info = (await client.get("/admin-api/system/auth/get-permission-info")).json()
        assert info["code"] == 0, info
        assert info["data"]["roles"] == ["operator" + suffix]
        assert "system:user:query" in info["data"]["permissions"]
        assert not ASSIGN_PERMISSIONS.intersection(info["data"]["permissions"])
        assert (await client.get("/admin-api/system/user/page")).json()["code"] == 0
        assert (await client.get("/admin-api/system/dept/post/page")).json()[
            "code"
        ] == SecurityErrorCodes.DENIED.code
        for action, data in (
            (
                "assign-user-role",
                {"userId": user_id, "roleIds": [role_id], "authorizationRevision": 1},
            ),
            (
                "assign-role-menu",
                {"roleId": role_id, "menuIds": [], "authorizationRevision": 1},
            ),
            (
                "assign-role-data-scope",
                {"roleId": role_id, "dataScope": 1, "authorizationRevision": 1},
            ),
        ):
            denied = await client.post("/admin-api/system/permission/" + action, json=data)
            assert denied.json()["code"] == SecurityErrorCodes.DENIED.code, action
        for path, params in (
            ("list-user-roles", {"userId": user_id}),
            ("list-role-menus", {"roleId": role_id}),
        ):
            denied_read = await client.get("/admin-api/system/permission/" + path, params=params)
            assert denied_read.json()["code"] == SecurityErrorCodes.DENIED.code, path
        simple = (await client.get("/admin-api/system/permission/menu/simple-list")).json()
        assert simple["code"] == 0, simple
        assert simple["data"]
        assert all(item["delegatable"] is True for item in simple["data"])
    finally:
        await client.aclose()


@pytest.mark.unit
@pytest.mark.parametrize(
    "domain, realm, account_id",
    [
        ("admin", SecurityRealm.ACCOUNT, "2"),
        ("member", SecurityRealm.ACCOUNT, "1"),
        ("admin", SecurityRealm.CLIENT, "1"),
    ],
)
async def test_assignment_services_require_admin_owner_before_lookup(domain, realm, account_id):
    identity = SimpleNamespace(account_id=account_id, domain=domain, realm=realm)
    policy = SystemAccessPolicyServiceImpl()
    policy.settings = SimpleNamespace(owner_user_id="1")
    policy.security = SimpleNamespace(require=lambda: identity)
    service = PermissionServiceImpl()
    service.access_policy = policy
    for method, args in (
        (PermissionServiceImpl.get_user_role_assignment, (2,)),
        (PermissionServiceImpl.get_role_menu_assignment, (7,)),
        (PermissionServiceImpl.assign_user_role, (2, {7}, 1)),
        (PermissionServiceImpl.assign_role_menu, (7, {10}, 1)),
        (
            PermissionServiceImpl.assign_role_data_scope,
            (SimpleNamespace(role_id=7, data_scope=1, authorization_revision=1),),
        ),
    ):
        with pytest.raises(SecurityException) as caught:
            await unwrap(method)(service, *args)
        assert caught.value.error_code is SecurityErrorCodes.DENIED


@pytest.mark.unit
async def test_permission_views_filter_actual_rows_when_menu_reads_disagree():
    from module_system.controller.admin.permission.menu_controller import MenuController
    from module_system.service.auth.auth_admin_auth_service_impl import AuthAdminAuthServiceImpl
    from module_system.service.permission.menu_service_impl import MenuServiceImpl

    def result(rows):
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    def action(key, code):
        return SimpleNamespace(
            id=key,
            creator="operator",
            permission=code,
            kind="action",
            component="",
            status=1,
            name="Button",
            sort=key,
            parent_id=0,
            ID_ROOT=0,
            url=None,
            data_permission=False,
        )

    user = SimpleNamespace(
        id=2,
        account_id="2",
        domain="admin",
        realm=SecurityRealm.ACCOUNT,
        authorization_revision="2:1",
        username="operator",
        nickname="Operator",
        avatar="",
        dept_id=None,
    )
    access = SystemAccessPolicyServiceImpl()
    access.settings = SimpleNamespace(owner_user_id="1")
    access.security = SimpleNamespace(require=lambda: user)
    regular = SimpleNamespace(id=7, code="operator", status=1)
    reserved = SimpleNamespace(id=8, code="super_admin", status=1)
    service = PermissionServiceImpl()
    service.access_policy = access
    service.authentication = SimpleNamespace(
        authorization_revision=AsyncMock(return_value=user.authorization_revision)
    )
    service.roles = SimpleNamespace(
        read_from_primary=AsyncMock(return_value=result([regular, reserved])),
        select_by_ids=AsyncMock(return_value=[regular, reserved]),
    )
    service.user_role_mapper = SimpleNamespace(
        select_list_by_user_id=AsyncMock(return_value=[SimpleNamespace(role_id=7)])
    )

    # 首批读取中这些 ID 均可分配，后一次返回的实际权限码已变化。
    blocked = {*ASSIGN_PERMISSIONS, "*:*:*"}
    actual = [
        action(1, "system:user:query"),
        *[action(i, code) for i, code in enumerate(sorted(blocked), 2)],
    ]
    earlier = [action(row.id, "system:user:query") for row in actual]
    service.role_menu_mapper = SimpleNamespace(
        select_list_by_role_ids=AsyncMock(
            return_value=[SimpleNamespace(menu_id=row.id) for row in actual]
        )
    )
    menus = MenuServiceImpl()
    menus.access_policy = access
    service.menus = access.menus = menus.menu_mapper = SimpleNamespace(
        read_from_primary=AsyncMock(return_value=result(actual)),
        select_list=AsyncMock(return_value=earlier),
        select_by_ids=AsyncMock(side_effect=lambda ids: [row for row in actual if row.id in ids]),
        select_list_by_req=AsyncMock(return_value=actual),
    )
    auth = AuthAdminAuthServiceImpl()
    auth.user_service = SimpleNamespace(get_user=AsyncMock(return_value=user))
    auth.permission_service = service
    auth.menu_service = menus

    snapshot = await service.permission_snapshot(user, binding="operator")
    assert snapshot.roles == {"operator"}
    assert snapshot.permissions == {"system:user:query"}
    simple = await MenuController.get_menu_simple_list(menus, access)
    assert [(item.id, item.delegatable) for item in simple.data] == [("1", True)]
    info = await auth.get_permission_info(user.id)
    assert info.roles == ["operator"]
    assert info.permissions == ["system:user:query"]
    assert await service.has_any_permissions(user.id, "system:user:query")
    for code in blocked:
        assert not await service.has_any_permissions(user.id, code)
        assert not await service.has_any_permission([regular], code)

    owner = SimpleNamespace(
        account_id="1", domain="admin", realm=SecurityRealm.ACCOUNT, authorization_revision="2:1"
    )
    snapshot = await service.permission_snapshot(owner, binding="owner")
    assert snapshot.permissions == {"*:*:*"}
    assert "super_admin" in snapshot.roles


@pytest.mark.unit
async def test_menu_simple_list_marks_delegatable_for_owner_and_filters_for_non_owner():
    from module_system.controller.admin.permission.menu_controller import MenuController
    from module_system.controller.admin.permission.vo.menu.menu_simple_resp_vo import (
        MenuSimpleRespVO,
    )
    from module_system.service.permission.menu_service_impl import MenuServiceImpl

    with pytest.raises(ValidationError):
        MenuSimpleRespVO(id="1", name="用户查询", parent_id="0", kind="action")

    def row(key, name, *, kind, parent_id=0, permission="", component=""):
        return SimpleNamespace(
            id=key,
            creator="operator",
            name=name,
            permission=permission,
            kind=kind,
            component=component,
            status=1,
            sort=key,
            parent_id=parent_id,
            ID_ROOT=0,
            url=None,
            data_permission=False,
        )

    all_menus = [
        row(1, "系统管理", kind="group"),
        row(2, "角色管理", kind="page", parent_id=1, component="system/role/index"),
        row(3, "角色查询", kind="action", parent_id=2, permission="system:permission:role:query"),
        row(
            4,
            "分配菜单",
            kind="action",
            parent_id=2,
            permission="system:permission:assign-role-menu",
        ),
        row(
            5,
            "分配数据权限",
            kind="action",
            parent_id=2,
            permission="system:permission:assign-role-data-scope",
        ),
        row(
            6,
            "分配用户角色",
            kind="action",
            parent_id=2,
            permission="system:permission:assign-user-role",
        ),
        row(7, "通配权限", kind="action", parent_id=2, permission="*:*:*"),
        row(8, "局部通配", kind="action", parent_id=2, permission="system:user:*"),
        row(9, "菜单管理", kind="page", parent_id=1, component="system/menu/index"),
        row(10, "菜单查询", kind="action", parent_id=9, permission="system:permission:menu:query"),
    ]

    owner = SimpleNamespace(account_id="1", domain="admin", realm=SecurityRealm.ACCOUNT)
    operator = SimpleNamespace(account_id="2", domain="admin", realm=SecurityRealm.ACCOUNT)
    current = owner

    access = SystemAccessPolicyServiceImpl()
    access.settings = SimpleNamespace(owner_user_id="1")
    access.security = SimpleNamespace(require=lambda: current)

    menu_service = MenuServiceImpl()
    menu_service.access_policy = access
    menu_service.menu_mapper = SimpleNamespace(select_list_by_req=AsyncMock(return_value=all_menus))

    owner_simple = await MenuController.get_menu_simple_list(menu_service, access)
    owner_flags = {item.id: item.delegatable for item in owner_simple.data}
    assert set(owner_flags) == {str(item.id) for item in all_menus}
    assert owner_flags["1"] is True
    assert owner_flags["2"] is True
    assert owner_flags["3"] is True
    for blocked_id in ("4", "5", "6", "7", "8", "9", "10"):
        assert owner_flags[blocked_id] is False

    current = operator
    operator_simple = await MenuController.get_menu_simple_list(menu_service, access)
    assert [(item.id, item.delegatable) for item in operator_simple.data] == [
        ("1", True),
        ("2", True),
        ("3", True),
    ]

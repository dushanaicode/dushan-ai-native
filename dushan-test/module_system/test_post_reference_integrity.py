from __future__ import annotations

import asyncio
from datetime import datetime
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from framework.common.exception import GlobalErrorCodeConstants
from framework.starter_database.connection.engine_entry import EngineEntry
from framework.starter_database.ddl.ddl_cli import DdlCli
from framework.starter_database.public import (
    BaseDO,
    DatabaseSettings,
    DataSourceSettings,
    SessionProvider,
)
from module_system.dal.dataobject.dept.dept_do import DeptDO
from module_system.dal.dataobject.dept.post_do import PostDO
from module_system.dal.dataobject.dept.user_post_do import UserPostDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.dal.mapper.dept.dept_user_post_mapper import DeptUserPostMapper
from module_system.dal.mapper.user.admin_user_mapper import AdminUserMapper

DdlCli._import_models("module_system")


def _sqlite_database_settings(db_url: str) -> tuple[DataSourceSettings, DatabaseSettings]:
    source = DataSourceSettings(
        name="primary",
        url=db_url,
        role="primary",
        weight=100,
        pool=None,
        tls=None,
    )
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(
        enabled=True,
        health_check_enabled=False,
        replication_check_enabled=False,
        slow_query_enabled=False,
        sources=[source],
    )
    return source, DatabaseSettings.model_validate(values)


@pytest.mark.unit
async def test_sqlite_post_reference_queries_detect_active_rows_and_ignore_soft_deleted(tmp_path):
    """真实 SQLite 验证两处岗位引用全局检查能识别有效占用并忽略软删记录。"""
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'post_ref_active.sqlite').as_posix()}"
    source, db_settings = _sqlite_database_settings(db_url)
    schema_engine = create_async_engine(db_url)
    now = datetime(2026, 12, 13, 0, 0, 0)
    try:
        async with asyncio.timeout(30):
            async with schema_engine.begin() as conn:
                await conn.run_sync(
                    lambda sync_conn: BaseDO.metadata.create_all(
                        sync_conn,
                        tables=[
                            DeptDO.__table__,
                            PostDO.__table__,
                            AdminUserDO.__table__,
                            UserPostDO.__table__,
                        ],
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO system_post (id, code, name, sort, status, creator, create_time, updater, update_time, deleted) "
                        "VALUES (101, 'p1', '关系占用岗', 1, 1, 'sys', :now, 'sys', :now, 0), "
                        "(102, 'p2', '数组占用岗', 2, 1, 'sys', :now, 'sys', :now, 0), "
                        "(103, 'p3', '软删占用岗', 3, 1, 'sys', :now, 'sys', :now, 0), "
                        "(104, 'p4', '完全空闲岗', 4, 1, 'sys', :now, 'sys', :now, 0)"
                    ),
                    {"now": now},
                )
                await conn.execute(
                    text(
                        "INSERT INTO system_users "
                        "(id, username, password, nickname, post_ids, status, creator, create_time, updater, update_time, deleted, credential_revision, must_change_password, authorization_revision) "
                        "VALUES "
                        "(201, 'reluser', 'h', '关系用户', '[]', 1, 'sys', :now, 'sys', :now, 0, 1, 0, 1), "
                        "(202, 'jsonuser', 'h', '数组用户', '[102]', 1, 'sys', :now, 'sys', :now, 0, 1, 0, 1), "
                        "(203, 'deluser', 'h', '已删用户', '[103]', 1, 'sys', :now, 'sys', :now, 1, 1, 0, 1)"
                    ),
                    {"now": now},
                )
                await conn.execute(
                    text(
                        "INSERT INTO system_user_post (id, user_id, post_id, creator, create_time, updater, update_time, deleted) "
                        "VALUES "
                        "(301, 201, 101, 'sys', :now, 'sys', :now, 0), "
                        "(302, 203, 103, 'sys', :now, 'sys', :now, 1)"
                    ),
                    {"now": now},
                )
    finally:
        await asyncio.wait_for(schema_engine.dispose(), timeout=10)

    provider = SessionProvider(db_settings)
    async with asyncio.timeout(30):
        async with provider.lifespan():
            entry = provider._transactions.registry.entries["primary"]
            assert isinstance(entry, EngineEntry)
            assert entry.source == source
            assert entry.statement_timeout_seconds == db_settings.pool.timeout_seconds
            assert entry.cleanup_timeout_seconds == db_settings.connect_timeout_seconds

            user_post_mapper = DeptUserPostMapper()
            user_post_mapper.session_provider = provider
            user_mapper = AdminUserMapper()
            user_mapper.session_provider = provider

            assert await user_post_mapper.exists_any_post_reference({101}) is True
            assert await user_post_mapper.exists_any_post_reference({102, 103, 104}) is False

            assert await user_mapper.exists_any_user_with_post_ids({102}) is True
            assert await user_mapper.exists_any_user_with_post_ids({101, 103, 104}) is False
            assert entry.leases == 0


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw_json", "expected"),
    [
        ("null", False),
        ("[]", False),
        ('["102"]', True),
    ],
)
async def test_sqlite_post_ids_handles_json_null_empty_and_digit_strings(
    tmp_path, raw_json, expected
):
    """JSON null 与空列表合法返回 False，数字字符串岗位编号正常识别。"""
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'post_ref_json.sqlite').as_posix()}"
    source, db_settings = _sqlite_database_settings(db_url)
    schema_engine = create_async_engine(db_url)
    now = datetime(2026, 12, 13, 0, 0, 0)
    try:
        async with asyncio.timeout(30):
            async with schema_engine.begin() as conn:
                await conn.run_sync(
                    lambda sync_conn: BaseDO.metadata.create_all(
                        sync_conn, tables=[AdminUserDO.__table__]
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO system_users "
                        "(id, username, password, nickname, post_ids, status, creator, create_time, updater, update_time, deleted, credential_revision, must_change_password, authorization_revision) "
                        "VALUES (210, 'u210', 'h', '用户', :raw_json, 1, 'sys', :now, 'sys', :now, 0, 1, 0, 1)"
                    ),
                    {"raw_json": raw_json, "now": now},
                )
    finally:
        await asyncio.wait_for(schema_engine.dispose(), timeout=10)

    provider = SessionProvider(db_settings)
    async with asyncio.timeout(30):
        async with provider.lifespan():
            entry = provider._transactions.registry.entries["primary"]
            assert isinstance(entry, EngineEntry)
            assert entry.source == source
            assert entry.statement_timeout_seconds == db_settings.pool.timeout_seconds
            assert entry.cleanup_timeout_seconds == db_settings.connect_timeout_seconds

            user_mapper = AdminUserMapper()
            user_mapper.session_provider = provider
            assert await user_mapper.exists_any_user_with_post_ids({102}) is expected
            assert entry.leases == 0


@pytest.mark.unit
@pytest.mark.parametrize(
    "raw_json",
    [
        '"[102]"',
        '{"id": 102}',
        "102",
        "[true]",
        '["bad"]',
        "[null]",
        "[1.5]",
    ],
)
async def test_sqlite_post_ids_raises_on_malformed_structure_or_elements(tmp_path, raw_json):
    """post_ids 为非列表或含非法元素时立即抛 ValueError，不得静默跳过放行岗位删除。"""
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'post_ref_malformed.sqlite').as_posix()}"
    source, db_settings = _sqlite_database_settings(db_url)
    schema_engine = create_async_engine(db_url)
    now = datetime(2026, 12, 13, 0, 0, 0)
    try:
        async with asyncio.timeout(30):
            async with schema_engine.begin() as conn:
                await conn.run_sync(
                    lambda sync_conn: BaseDO.metadata.create_all(
                        sync_conn, tables=[AdminUserDO.__table__]
                    )
                )
                await conn.execute(
                    text(
                        "INSERT INTO system_users "
                        "(id, username, password, nickname, post_ids, status, creator, create_time, updater, update_time, deleted, credential_revision, must_change_password, authorization_revision) "
                        "VALUES (211, 'u211', 'h', '异常用户', :raw_json, 1, 'sys', :now, 'sys', :now, 0, 1, 0, 1)"
                    ),
                    {"raw_json": raw_json, "now": now},
                )
    finally:
        await asyncio.wait_for(schema_engine.dispose(), timeout=10)

    provider = SessionProvider(db_settings)
    async with asyncio.timeout(30):
        async with provider.lifespan():
            entry = provider._transactions.registry.entries["primary"]
            assert isinstance(entry, EngineEntry)
            assert entry.source == source
            assert entry.statement_timeout_seconds == db_settings.pool.timeout_seconds
            assert entry.cleanup_timeout_seconds == db_settings.connect_timeout_seconds

            user_mapper = AdminUserMapper()
            user_mapper.session_provider = provider
            with pytest.raises(ValueError):
                await user_mapper.exists_any_user_with_post_ids({102})
            assert entry.leases == 0


@pytest.mark.asyncio(loop_scope="module")
async def test_mysql_restricted_admin_cannot_delete_post_referenced_by_invisible_user(
    admin_client, system_app, system_database
):
    """真库核验：数据权限受限管理员删除被不可见员工通过关系表或用户表数组占用的岗位时，单删和批删均整批拒绝。"""
    suffix = uuid4().hex[:8]
    async with asyncio.timeout(90):
        dept_a = (
            await admin_client.post(
                "/admin-api/system/dept/create",
                json={"name": f"部门甲{suffix}", "sort": 1, "status": 1},
            )
        ).json()["data"]
        dept_b = (
            await admin_client.post(
                "/admin-api/system/dept/create",
                json={"name": f"部门乙{suffix}", "sort": 2, "status": 1},
            )
        ).json()["data"]

        post_rel = (
            await admin_client.post(
                "/admin-api/system/dept/post/create",
                json={"name": f"关系岗{suffix}", "code": f"rel_{suffix}", "sort": 1, "status": 1},
            )
        ).json()["data"]
        post_json = (
            await admin_client.post(
                "/admin-api/system/dept/post/create",
                json={"name": f"数组岗{suffix}", "code": f"json_{suffix}", "sort": 2, "status": 1},
            )
        ).json()["data"]
        post_free = (
            await admin_client.post(
                "/admin-api/system/dept/post/create",
                json={"name": f"空闲岗{suffix}", "code": f"free_{suffix}", "sort": 3, "status": 1},
            )
        ).json()["data"]

        # 在部门乙创建员工：绑定关系岗和数组岗，再人为拆分两处存储，验证每处单独都能拦截删除。
        hidden_user = (
            await admin_client.post(
                "/admin-api/system/user/create",
                json={
                    "username": f"hidden{suffix}",
                    "nickname": "不可见员工",
                    "password": "ValidPassword1!",
                    "deptId": dept_b,
                    "postIds": [post_rel, post_json],
                },
            )
        ).json()["data"]
        with system_database[2].cursor() as cursor:
            cursor.execute(
                "UPDATE system_users SET post_ids = %s WHERE id = %s",
                (f"[{int(post_json)}]", int(hidden_user)),
            )
            cursor.execute(
                "UPDATE system_user_post SET deleted = 1 WHERE user_id = %s AND post_id = %s",
                (int(hidden_user), int(post_json)),
            )

        # 创建只有部门甲数据范围和岗位删除权限的受限角色与管理员。
        role_id = (
            await admin_client.post(
                "/admin-api/system/permission/role/create",
                json={"name": f"限权岗位员{suffix}", "code": f"postdel_{suffix}", "sort": 1},
            )
        ).json()["data"]
        with system_database[2].cursor() as cursor:
            cursor.execute("SELECT id, parent_id, permission FROM system_menu WHERE deleted = 0")
            menu_rows = cursor.fetchall()
        parent_map = {row[0]: row[1] for row in menu_rows}
        selected_menus: set[int] = set()
        for menu_id, _, perm in menu_rows:
            if perm in ("system:dept:post:delete", "system:dept:post:query"):
                current = menu_id
                while current and current != 0:
                    selected_menus.add(current)
                    current = parent_map.get(current, 0)
        menu_ids = [str(mid) for mid in sorted(selected_menus)]
        assert menu_ids, "缺少岗位删除菜单权限种子"
        role_menu_state = (
            await admin_client.get(
                "/admin-api/system/permission/list-role-menus", params={"roleId": role_id}
            )
        ).json()
        assert role_menu_state["code"] == 0, role_menu_state
        assign_menu = (
            await admin_client.post(
                "/admin-api/system/permission/assign-role-menu",
                json={
                    "roleId": role_id,
                    "menuIds": menu_ids,
                    "authorizationRevision": role_menu_state["data"]["authorizationRevision"],
                },
            )
        ).json()
        assert assign_menu["code"] == 0, assign_menu
        role_scope_state = (
            await admin_client.get(
                "/admin-api/system/permission/list-role-menus", params={"roleId": role_id}
            )
        ).json()
        assert role_scope_state["code"] == 0, role_scope_state
        assign_scope = (
            await admin_client.post(
                "/admin-api/system/permission/assign-role-data-scope",
                json={
                    "roleId": role_id,
                    "dataScope": 3,
                    "dataScopeDeptIds": [],
                    "authorizationRevision": role_scope_state["data"]["authorizationRevision"],
                },
            )
        ).json()
        assert assign_scope["code"] == 0, assign_scope

        operator_name = f"postop{suffix}"
        operator_id = (
            await admin_client.post(
                "/admin-api/system/user/create",
                json={
                    "username": operator_name,
                    "nickname": "受限管理员",
                    "password": "ValidPassword1!",
                    "deptId": dept_a,
                },
            )
        ).json()["data"]
        user_role_state = (
            await admin_client.get(
                "/admin-api/system/permission/list-user-roles", params={"userId": operator_id}
            )
        ).json()
        assert user_role_state["code"] == 0, user_role_state
        assign_role = (
            await admin_client.post(
                "/admin-api/system/permission/assign-user-role",
                json={
                    "userId": operator_id,
                    "roleIds": [role_id],
                    "authorizationRevision": user_role_state["data"]["authorizationRevision"],
                },
            )
        ).json()
        assert assign_role["code"] == 0, assign_role

        async with AsyncClient(
            transport=ASGITransport(app=system_app), base_url="http://testserver"
        ) as restricted_client:
            login = (
                await restricted_client.post(
                    "/admin-api/system/auth/login",
                    json={"username": operator_name, "password": "ValidPassword1!"},
                )
            ).json()
            assert login["code"] == 0, login
            restricted_client.headers["Authorization"] = "Bearer " + login["data"]["accessToken"]

            # 1. 仅在 system_user_post 存在不可见用户引用 -> 单删拒绝
            single_rel = (
                await restricted_client.delete(
                    "/admin-api/system/dept/post/delete", params={"id": post_rel}
                )
            ).json()
            assert single_rel["code"] == GlobalErrorCodeConstants.CONFLICT.code, single_rel

            # 2. 仅在 system_users.post_ids 存在不可见用户引用 -> 单删拒绝
            single_json = (
                await restricted_client.delete(
                    "/admin-api/system/dept/post/delete", params={"id": post_json}
                )
            ).json()
            assert single_json["code"] == GlobalErrorCodeConstants.CONFLICT.code, single_json

            # 3. 批量删除包含空闲岗和占用岗 -> 整批拒绝，空闲岗也不得被删
            batch_blocked = (
                await restricted_client.delete(
                    "/admin-api/system/dept/post/delete-list",
                    params=[("ids", post_free), ("ids", post_json)],
                )
            ).json()
            assert batch_blocked["code"] == GlobalErrorCodeConstants.CONFLICT.code, batch_blocked

            still_exists = (
                await restricted_client.get(
                    "/admin-api/system/dept/post/get", params={"id": post_free}
                )
            ).json()
            assert still_exists["code"] == 0 and still_exists["data"]["id"] == post_free

            # 4. 仅删除空闲岗成功
            delete_free = (
                await restricted_client.delete(
                    "/admin-api/system/dept/post/delete", params={"id": post_free}
                )
            ).json()
            assert delete_free["code"] == 0, delete_free

"""认证主读授权版本、双凭据注销、员工空角色筛选与菜单树转换契约测试。"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import create_engine, insert

from fixtures.config_factory import ConfigFactory
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.page import PageResult
from framework.starter_database.connection.engine_entry import EngineEntry
from framework.starter_database.public import DatabaseSettings, DataSourceSettings, SessionProvider
from framework.starter_security.public import (
    OpaqueToken,
    SecurityErrorCodes,
    SecurityException,
)
from module_system.controller.admin.auth.auth_controller import AuthController
from module_system.controller.admin.user.vo.user.user_page_req_vo import UserPageReqVO
from module_system.convert.auth.auth_convert import AuthConvert
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
from module_system.dal.dataobject.permission.authorization_revision_do import (
    AuthorizationRevisionDO,
)
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.dal.mapper.auth.system_authentication_mapper import SystemAuthenticationMapper
from module_system.definitions.enums.logger.login_log_type_enum import LoginLogTypeEnum
from module_system.service.auth.auth_admin_auth_service_impl import AuthAdminAuthServiceImpl
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl
from module_system.service.user.admin_user_service_impl import AdminUserServiceImpl

pytestmark = pytest.mark.unit


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _make_workloads():
    entered: list[str] = []

    @asynccontextmanager
    async def scope(name: str):
        entered.append(name)
        yield

    return SimpleNamespace(scope=scope, entered=entered)


def _menu(
    menu_id: int,
    parent_id: int,
    *,
    name: str | None = None,
    kind: str = "page",
    path: str | None = "/item",
    icon: str | None = "icon",
    sort: int = 1,
) -> MenuDO:
    return MenuDO(
        id=menu_id,
        parent_id=parent_id,
        name=name if name is not None else f"menu-{menu_id}",
        kind=kind,
        path=path,
        component="",
        component_name="",
        icon=icon,
        sort=sort,
        visible=True,
        keep_alive=False,
        always_show=False,
        status=StatusEnum.ENABLE.code,
        permission="",
        url=None,
        data_permission=False,
    )


# ---------------------------------------------------------------------------
# 1. 认证主读拒绝缺失全局或主体授权版本，保留合法 0
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("global_revision", "user_revision"),
    [
        (None, 1),
        (1, None),
        (None, None),
    ],
)
async def test_authentication_mapper_authorization_revision_rejects_missing_version(
    global_revision: int | None, user_revision: int | None
):
    """全局或主体授权版本为 None 时必须直接报 ValueError，禁止拼出 None 版本串。"""
    mapper = SystemAuthenticationMapper(SimpleNamespace())  # type: ignore[arg-type]
    mapper._read_revision = AsyncMock(
        return_value=[{"global_revision": global_revision, "user_revision": user_revision}]
    )
    with pytest.raises(ValueError):
        await mapper.authorization_revision(1001)


async def test_authentication_mapper_authorization_revision_preserves_zero():
    """全局和主体授权版本为 0 时必须合法保留为 0:0。"""
    mapper = SystemAuthenticationMapper(SimpleNamespace())  # type: ignore[arg-type]
    mapper._read_revision = AsyncMock(return_value=[{"global_revision": 0, "user_revision": 0}])
    assert await mapper.authorization_revision(1001) == "0:0"


async def test_authentication_mapper_authorization_revision_rejects_missing_global_row_in_sqlite(
    tmp_path,
):
    """真实主库投影在全局授权版本行缺失时直接报错，不会返回 None:1。"""
    db_file = (tmp_path / "auth_rev.db").as_posix()
    db_url = f"sqlite+aiosqlite:///{db_file}"
    sync_engine = create_engine(f"sqlite:///{db_file}")
    try:
        AdminUserDO.__table__.create(sync_engine, checkfirst=True)
        AuthorizationRevisionDO.__table__.create(sync_engine, checkfirst=True)
        now = _now()
        with sync_engine.begin() as conn:
            conn.execute(
                insert(AdminUserDO).values(
                    id=1001,
                    username="rev_admin",
                    password="encoded",
                    nickname="管理甲",
                    status=StatusEnum.ENABLE.code,
                    credential_revision=1,
                    authorization_revision=0,
                    must_change_password=False,
                    create_time=now,
                    update_time=now,
                    deleted=False,
                )
            )
    finally:
        sync_engine.dispose()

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
    db_settings = DatabaseSettings.model_validate(values)
    database = SessionProvider(db_settings)
    async with asyncio.timeout(10):
        async with database.lifespan():
            entry = database._transactions.registry.entries["primary"]
            assert isinstance(entry, EngineEntry)
            assert entry.source == source
            assert entry.statement_timeout_seconds == db_settings.pool.timeout_seconds
            assert entry.cleanup_timeout_seconds == db_settings.connect_timeout_seconds
            mapper = SystemAuthenticationMapper(database)
            with pytest.raises(ValueError, match="全局授权版本"):
                await mapper.authorization_revision(1001)

            sync_engine = create_engine(f"sqlite:///{db_file}")
            try:
                with sync_engine.begin() as conn:
                    conn.execute(
                        insert(AuthorizationRevisionDO).values(
                            id=1,
                            revision=0,
                            create_time=now,
                            update_time=now,
                            deleted=False,
                        )
                    )
            finally:
                sync_engine.dispose()

            assert await mapper.authorization_revision(1001) == "0:0"
            # 共用同一查询结构时，不同账号的绑定和值必须彼此独立。
            current, missing = await asyncio.gather(
                mapper.authorization_revision(1001),
                mapper.authorization_revision(1002),
                return_exceptions=True,
            )
            assert current == "0:0"
            assert isinstance(missing, ValueError) and "授权主体" in str(missing)
            assert entry.leases == 0


# ---------------------------------------------------------------------------
# 2. 管理员双凭据注销：控制器转发双凭据、核对域与会话族再撤销、冲突拒清 Cookie
# ---------------------------------------------------------------------------


async def test_admin_logout_controller_dispatches_dual_credentials_to_logout_session():
    """同时携带 Bearer 与刷新 Cookie 时，管理端退出必须调用 logout_session 一起核对注销。"""
    access_secret = OpaqueToken.generate()
    refresh_secret = OpaqueToken.generate()
    settings = SimpleNamespace(
        refresh_cookie_name="system_refresh",
        refresh_cookie_secure=False,
        allowed_origins=("https://admin.example.com",),
    )
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin-api/system/auth/logout",
            "headers": [
                (b"origin", b"https://admin.example.com"),
                (b"cookie", f"system_refresh={refresh_secret}".encode()),
            ],
        }
    )
    response = Response()
    auth = SimpleNamespace(
        logout=AsyncMock(),
        logout_by_refresh_token=AsyncMock(),
        logout_session=AsyncMock(),
    )

    result = await AuthController.logout(
        request=request,
        response=response,
        auth=auth,
        settings=settings,
        credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=access_secret),
    )
    assert result.code == 0 and result.data is True
    auth.logout_session.assert_awaited_once_with(
        access_secret, refresh_secret, LoginLogTypeEnum.LOGOUT_SELF.code
    )
    auth.logout.assert_not_awaited()
    auth.logout_by_refresh_token.assert_not_awaited()
    assert 'system_refresh=""' in response.headers["set-cookie"]


async def test_admin_logout_session_handles_same_family_miss_and_cross_family_conflict():
    """管理端双凭据注销：同族只撤一次记一条日志，Bearer 未命中仍撤刷新族，异族冲突零写并拒清 Cookie。"""
    access_a = OpaqueToken.generate()
    refresh_a = OpaqueToken.generate()
    access_b = OpaqueToken.generate()
    refresh_b = OpaqueToken.generate()
    unknown_access = OpaqueToken.generate()
    member_access = OpaqueToken.generate()
    other_app_refresh = OpaqueToken.generate()
    now = _now()

    access_rows = {
        OpaqueToken.digest(access_a): OAuth2AccessTokenDO(
            id=1,
            token_digest=OpaqueToken.digest(access_a),
            user_id=1001,
            user_type=UserTypeEnum.ADMIN.code,
            client_id="default",
            family_id="fam-a",
            credential_revision=1,
            revoked=False,
            expires_time=now + timedelta(hours=1),
            application_id="admin",
            domain="admin",
        ),
        OpaqueToken.digest(access_b): OAuth2AccessTokenDO(
            id=2,
            token_digest=OpaqueToken.digest(access_b),
            user_id=1002,
            user_type=UserTypeEnum.ADMIN.code,
            client_id="default",
            family_id="fam-b",
            credential_revision=1,
            revoked=False,
            expires_time=now + timedelta(hours=1),
            application_id="admin",
            domain="admin",
        ),
        OpaqueToken.digest(member_access): OAuth2AccessTokenDO(
            id=3,
            token_digest=OpaqueToken.digest(member_access),
            user_id=2001,
            user_type=UserTypeEnum.MEMBER.code,
            client_id="member",
            family_id="fam-member",
            credential_revision=1,
            revoked=False,
            expires_time=now + timedelta(hours=1),
            application_id="admin",
            domain="member",
        ),
    }
    refresh_rows = {
        OpaqueToken.digest(refresh_a): OAuth2RefreshTokenDO(
            id=11,
            token_digest=OpaqueToken.digest(refresh_a),
            user_id=1001,
            user_type=UserTypeEnum.ADMIN.code,
            client_id="default",
            family_id="fam-a",
            credential_revision=1,
            revoked=False,
            expires_time=now + timedelta(days=30),
            application_id="admin",
            domain="admin",
        ),
        OpaqueToken.digest(refresh_b): OAuth2RefreshTokenDO(
            id=12,
            token_digest=OpaqueToken.digest(refresh_b),
            user_id=1002,
            user_type=UserTypeEnum.ADMIN.code,
            client_id="default",
            family_id="fam-b",
            credential_revision=1,
            revoked=False,
            expires_time=now + timedelta(days=30),
            application_id="admin",
            domain="admin",
        ),
        OpaqueToken.digest(other_app_refresh): OAuth2RefreshTokenDO(
            id=13,
            token_digest=OpaqueToken.digest(other_app_refresh),
            user_id=1001,
            user_type=UserTypeEnum.ADMIN.code,
            client_id="default",
            family_id="fam-other-app",
            credential_revision=1,
            revoked=False,
            expires_time=now + timedelta(days=30),
            application_id="other-app",
            domain="admin",
        ),
    }

    tokens = OAuth2TokenServiceImpl()
    tokens.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin", "member")
    )
    tokens.access_tokens = SimpleNamespace(select_by_digest=AsyncMock(side_effect=access_rows.get))
    tokens.refresh_tokens = SimpleNamespace(
        select_by_digest=AsyncMock(side_effect=refresh_rows.get)
    )
    tokens._revoke_family = AsyncMock()
    tokens.remove_access_token = unwrap(OAuth2TokenServiceImpl.remove_access_token).__get__(tokens)
    tokens.remove_refresh_token = unwrap(OAuth2TokenServiceImpl.remove_refresh_token).__get__(
        tokens
    )
    tokens.revoke_logout_credentials = unwrap(
        OAuth2TokenServiceImpl.revoke_logout_credentials
    ).__get__(tokens)

    auth = AuthAdminAuthServiceImpl()
    auth.security_settings = tokens.settings
    auth.oauth2_token_service = tokens
    auth.workloads = _make_workloads()
    auth._create_logout_log = AsyncMock()

    # 1. 同族双凭据 -> 仅撤销一次 fam-a，仅记一条登出日志
    await auth.logout_session(access_a, refresh_a, LoginLogTypeEnum.LOGOUT_SELF.code)
    tokens._revoke_family.assert_awaited_once_with("fam-a")
    auth._create_logout_log.assert_awaited_once_with(
        1001, UserTypeEnum.ADMIN.code, LoginLogTypeEnum.LOGOUT_SELF.code
    )

    # 2. 异族冲突（甲 Bearer + 乙 Cookie）-> 抛 INVALID，零撤销、零日志
    tokens._revoke_family.reset_mock()
    auth._create_logout_log.reset_mock()
    with pytest.raises(SecurityException) as conflict_err:
        await auth.logout_session(access_a, refresh_b, LoginLogTypeEnum.LOGOUT_SELF.code)
    assert conflict_err.value.error_code is SecurityErrorCodes.INVALID
    tokens._revoke_family.assert_not_awaited()
    auth._create_logout_log.assert_not_awaited()

    # 3. 未知 Bearer + 有效刷新 Cookie -> 撤销刷新族 fam-a
    tokens._revoke_family.reset_mock()
    auth._create_logout_log.reset_mock()
    await auth.logout_session(unknown_access, refresh_a, LoginLogTypeEnum.LOGOUT_SELF.code)
    tokens._revoke_family.assert_awaited_once_with("fam-a")
    auth._create_logout_log.assert_awaited_once_with(
        1001, UserTypeEnum.ADMIN.code, LoginLogTypeEnum.LOGOUT_SELF.code
    )

    # 4. 异域会员 Bearer + 管理端刷新 Cookie -> 会员令牌不被误撤，管理端刷新族被撤销
    tokens._revoke_family.reset_mock()
    auth._create_logout_log.reset_mock()
    await auth.logout_session(member_access, refresh_a, LoginLogTypeEnum.LOGOUT_SELF.code)
    tokens._revoke_family.assert_awaited_once_with("fam-a")

    # 5. 错应用刷新 Cookie 单独提交 -> 不撤销其他应用会话族
    tokens._revoke_family.reset_mock()
    auth._create_logout_log.reset_mock()
    await auth.logout_session(None, other_app_refresh, LoginLogTypeEnum.LOGOUT_SELF.code)
    tokens._revoke_family.assert_not_awaited()
    auth._create_logout_log.assert_not_awaited()

    # 6. 格式非法 Bearer + 未知刷新 Cookie（及对称反例）-> 抛 INVALID
    for pair in (("short", unknown_access), (unknown_access, "short"), ("short", "short")):
        tokens._revoke_family.reset_mock()
        with pytest.raises(SecurityException) as bad_err:
            await auth.logout_session(pair[0], pair[1], LoginLogTypeEnum.LOGOUT_SELF.code)
        assert bad_err.value.error_code is SecurityErrorCodes.INVALID
        tokens._revoke_family.assert_not_awaited()

    # 7. 格式非法 Bearer + 有效刷新 Cookie -> 撤销刷新族 fam-a
    tokens._revoke_family.reset_mock()
    await auth.logout_session("short", refresh_a, LoginLogTypeEnum.LOGOUT_SELF.code)
    tokens._revoke_family.assert_awaited_once_with("fam-a")


# ---------------------------------------------------------------------------
# 3. 员工服务空角色筛选直接返回空页，不扩大查询
# ---------------------------------------------------------------------------


async def test_admin_user_service_empty_role_filter_short_circuits_without_querying_mapper():
    """按无成员角色筛选员工分页（及复用分页的导出）时直接返回空页，不触发部门与用户查询。"""
    service = AdminUserServiceImpl()
    service.permission_service = SimpleNamespace(
        get_user_role_id_list_by_role_id=AsyncMock(return_value=set())
    )
    service.dept_service = SimpleNamespace(get_child_dept_list=AsyncMock())
    service.user_mapper = SimpleNamespace(
        select_page=AsyncMock(return_value=PageResult(items=[SimpleNamespace(id=1)], total=1))
    )

    result = await service.get_user_page(UserPageReqVO(page=1, page_size=10, role_id="9999"))
    assert result == PageResult(items=[], total=0)
    service.dept_service.get_child_dept_list.assert_not_awaited()
    service.user_mapper.select_page.assert_not_awaited()


# ---------------------------------------------------------------------------
# 4. AuthConvert 拒绝非空菜单列缺失并拦截菜单层级成环
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("missing_field", ["path", "icon"])
def test_auth_convert_rejects_null_non_nullable_menu_fields_and_preserves_empty_string(
    missing_field: str,
):
    """非空列 path、icon 缺失（None）直接报错，合法空字符串保持原值。"""
    valid_empty = _menu(10, 0, path="", icon="")
    converted = AuthConvert._convert_tree_node(valid_empty)
    assert converted.path == ""
    assert converted.icon == ""

    corrupted = _menu(
        11,
        0,
        path=None if missing_field == "path" else "/ok",
        icon=None if missing_field == "icon" else "ic",
    )
    with pytest.raises(ValueError):
        AuthConvert._convert_tree_node(corrupted)


def test_auth_convert_build_menu_tree_rejects_cycles():
    """菜单层级存在重复节点、单节点自环或二元互环时直接报 ValueError，避免递归溢出。"""
    duplicate_id_cycle = [
        _menu(1, 0, kind="group", path="/a", icon="a"),
        _menu(2, 1, kind="group", path="/b", icon="b"),
        _menu(1, 2, kind="group", path="/a", icon="a"),
    ]
    with pytest.raises(ValueError, match="循环"):
        AuthConvert._build_menu_tree(duplicate_id_cycle)

    self_cycle = [_menu(1, 1, kind="group", path="/self", icon="s")]
    with pytest.raises(ValueError, match="循环"):
        AuthConvert._build_menu_tree(self_cycle)

    disconnected_cycle = [
        _menu(10, 20, kind="group", path="/x", icon="x"),
        _menu(20, 10, kind="group", path="/y", icon="y"),
    ]
    with pytest.raises(ValueError, match="循环"):
        AuthConvert._build_menu_tree(disconnected_cycle)


async def test_get_permission_info_excludes_disabled_roles_and_short_circuits_when_all_disabled():
    """获取权限信息时全部角色停用直接返回空授权，部分停用时仅按已启用角色查询菜单。"""
    user = AdminUserDO(
        id=1001,
        username="ops",
        nickname="运维",
        password="encoded-password",
        status=StatusEnum.ENABLE.code,
        avatar=None,
        dept_id=10,
    )

    # 1. 关联角色 {1, 2} 但全部停用：直接返回空授权，不查角色菜单也不查菜单详情
    all_disabled_service = AuthAdminAuthServiceImpl()
    all_disabled_service.user_service = SimpleNamespace(get_user=AsyncMock(return_value=user))
    all_disabled_service.permission_service = SimpleNamespace(
        get_user_role_id_list_by_user_id=AsyncMock(return_value={1, 2}),
        get_enable_user_role_list_by_user_id_from_cache=AsyncMock(return_value=[]),
        get_role_menu_list_by_role_ids=AsyncMock(return_value={101, 102}),
    )
    all_disabled_service.menu_service = SimpleNamespace(
        get_menu_list_by_ids=AsyncMock(return_value=[_menu(101, 0, path="/secret", icon="s")]),
        filter_disable_menus=AsyncMock(return_value=[]),
    )

    empty_info = await all_disabled_service.get_permission_info(1001)
    assert empty_info is not None
    assert empty_info.roles == []
    assert empty_info.permissions == []
    assert empty_info.menus == []
    all_disabled_service.permission_service.get_role_menu_list_by_role_ids.assert_not_awaited()
    all_disabled_service.menu_service.get_menu_list_by_ids.assert_not_awaited()

    # 2. 关联角色 {1, 2} 且仅角色 1 启用：仅按 {1} 查询菜单，绝不带上停用角色 2
    enabled_role = SimpleNamespace(id=1, code="ops", name="运维", status=StatusEnum.ENABLE.code)
    allowed_menu = _menu(101, 0, kind="page", path="/ops", icon="ops")
    allowed_menu.permission = "system:ops:query"

    partial_service = AuthAdminAuthServiceImpl()
    partial_service.user_service = SimpleNamespace(get_user=AsyncMock(return_value=user))
    partial_service.permission_service = SimpleNamespace(
        get_user_role_id_list_by_user_id=AsyncMock(return_value={1, 2}),
        get_enable_user_role_list_by_user_id_from_cache=AsyncMock(return_value=[enabled_role]),
        get_role_menu_list_by_role_ids=AsyncMock(return_value={101}),
    )
    partial_service.menu_service = SimpleNamespace(
        get_menu_list_by_ids=AsyncMock(return_value=[allowed_menu]),
        filter_disable_menus=AsyncMock(return_value=[allowed_menu]),
    )

    partial_info = await partial_service.get_permission_info(1001)
    assert partial_info is not None
    partial_service.permission_service.get_role_menu_list_by_role_ids.assert_awaited_once_with({1})
    assert partial_info.roles == ["ops"]
    assert partial_info.permissions == ["system:ops:query"]
    assert [node.id for node in partial_info.menus] == ["101"]

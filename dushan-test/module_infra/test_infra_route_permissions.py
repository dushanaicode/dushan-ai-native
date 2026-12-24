from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.routing import APIRoute, _iter_routes_with_context

from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.model.identity_binding import IdentityBinding
from framework.starter_security.public import (
    LoginSession,
    PermissionSnapshot,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
)
from framework.starter_web.routing.route_policy import RoutePolicy
from module_infra.framework.websocket.event.cache_monitor_message_event import (
    CacheMonitorMessageEvent,
)
from module_infra.framework.websocket.event.server_monitor_message_event import (
    ServerMonitorMessageEvent,
)
from module_infra.framework.websocket.event.server_usage_message_event import (
    ServerUsageMessageEvent,
)
from module_infra.framework.websocket.handler.cache_monitor_message_handler import (
    CacheMonitorMessageHandler,
)
from module_infra.framework.websocket.handler.server_monitor_message_handler import (
    ServerMonitorMessageHandler,
)
from module_infra.framework.websocket.handler.server_usage_message_handler import (
    ServerUsageMessageHandler,
)
from module_infra.router import routers

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
SQL_ROOT = ROOT / "dushan-backend/sql"
DIALECTS = ("mysql", "tidb", "oceanbase", "postgresql", "opengauss", "kingbase", "dm")

ROUTES = {
    (method, context.path if context else route.path): route.endpoint
    for router in routers
    for route, context in _iter_routes_with_context(router.routes)
    if isinstance(route, APIRoute)
    for method in route.methods
}

CACHE_ROUTE_PERMISSIONS = {
    ("GET", "/cache/get-monitor-info"): ("infra:cache:get-monitor-info",),
    ("GET", "/cache/monitor/cleanup-presets"): ("infra:cache:get-names",),
    ("GET", "/cache/monitor/get-names"): ("infra:cache:get-names",),
    ("GET", "/cache/monitor/get-keys"): ("infra:cache:get-names",),
    ("GET", "/cache/monitor/get-value"): ("infra:cache:get-names",),
    ("GET", "/cache/monitor/db-list"): ("infra:cache:get-names",),
    ("GET", "/cache/monitor/db-keys"): ("infra:cache:get-names",),
    ("GET", "/cache/monitor/key-detail"): ("infra:cache:get-names",),
    ("POST", "/cache/monitor/cleanup-preset"): ("infra:cache:delete",),
    ("DELETE", "/cache/monitor/clear-cache-name"): ("infra:cache:delete",),
    ("DELETE", "/cache/monitor/clear-cache-key"): ("infra:cache:delete",),
    ("DELETE", "/cache/monitor/clear-cache-all"): ("infra:cache:delete",),
    ("DELETE", "/cache/monitor/delete-key"): ("infra:cache:delete",),
}


def policy(method, path):
    return getattr(ROUTES[(method, "/admin-api/infra" + path)], RoutePolicy.ATTRIBUTE)


def _session(*, account_id: str) -> LoginSession:
    return LoginSession(
        application_id="dushan-ai-native",
        domain="admin",
        token_digest="b" * 64,
        session_id="1",
        family_id="fam-cache-1",
        account_id=account_id,
        realm=SecurityRealm.ACCOUNT,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        revoked=False,
        account_enabled=True,
        credential_revision=1,
        current_credential_revision=1,
        authorization_revision="1:1",
        scopes=frozenset(),
        dept_id=None,
    )


def _security_service() -> SecurityService:
    svc = SecurityService.__new__(SecurityService)
    svc._request_access = None
    svc.settings = SimpleNamespace(domains=("admin",), default_domain="admin")
    return svc


@pytest.mark.parametrize(
    "method,path,permissions,mode",
    [
        ("GET", "/file/config/simple-list", ("infra:file:query",), "all"),
        ("POST", "/file/config/test", ("infra:file:config:update",), "all"),
        (
            "GET",
            "/data-source/list-by-status",
            ("infra:data-source:query", "infra:codegen:query"),
            "any",
        ),
    ],
)
def test_corrected_route_permissions(method, path, permissions, mode):
    declared = policy(method, path)
    assert (declared.permissions, declared.permission_mode) == (permissions, mode)


def test_create_job_requires_account_and_permission():
    declared = policy("POST", "/job/create")
    assert declared.realm is SecurityRealm.ACCOUNT
    assert declared.permissions == ("infra:job:create",)
    assert declared.roles == ()


@pytest.mark.parametrize(
    "definition,permission",
    [
        (CacheMonitorMessageEvent.__socket_event__, "infra:cache:get-monitor-info"),
        (CacheMonitorMessageHandler.__socket_handler__, "infra:cache:get-monitor-info"),
        (ServerMonitorMessageEvent.__socket_event__, "infra:server:list"),
        (ServerMonitorMessageHandler.__socket_handler__, "infra:server:list"),
        (ServerUsageMessageEvent.__socket_event__, "infra:server:list"),
        (ServerUsageMessageHandler.__socket_handler__, "infra:server:list"),
    ],
)
def test_websocket_monitor_permissions_match_http_menu_codes(definition, permission):
    assert definition.policy.permissions == (permission,)


def test_redis_cache_routes_declare_explicit_permissions_and_super_admin_guard():
    """全部缓存监控与管理路由必须声明显式权限码，并保持超管控制面硬守卫。"""
    actual_cache_routes = {
        (method, path.removeprefix("/admin-api/infra"))
        for method, path in ROUTES
        if path.startswith("/admin-api/infra/cache/")
    }
    assert actual_cache_routes == set(CACHE_ROUTE_PERMISSIONS)
    for (method, path), expected_permissions in CACHE_ROUTE_PERMISSIONS.items():
        declared = policy(method, path)
        assert declared.permissions == expected_permissions, f"{method} {path}"
        assert declared.permission_mode == "all", f"{method} {path}"
        assert declared.roles == ("super_admin",), f"{method} {path}"
        assert declared.realm is SecurityRealm.ACCOUNT, f"{method} {path}"


async def test_redis_cache_authorization_allows_owner_and_rejects_others():
    """超级管理员全放行；普通角色、缺权限码或非超管即使持权限码均被拒绝。"""
    security = _security_service()
    owner_session = _session(account_id="10100000010001")
    common_session = _session(account_id="10100000010002")

    owner_snapshot = PermissionSnapshot(
        binding=IdentityBinding.build(owner_session),
        revision="1:1",
        roles=frozenset({"super_admin"}),
        permissions=frozenset({"*:*:*"}),
    )
    super_without_perm = PermissionSnapshot(
        binding=IdentityBinding.build(owner_session),
        revision="1:1",
        roles=frozenset({"super_admin"}),
        permissions=frozenset(),
    )
    super_query_only = PermissionSnapshot(
        binding=IdentityBinding.build(owner_session),
        revision="1:1",
        roles=frozenset({"super_admin"}),
        permissions=frozenset({"infra:cache:get-names"}),
    )
    common_snapshot = PermissionSnapshot(
        binding=IdentityBinding.build(common_session),
        revision="1:1",
        roles=frozenset({"common"}),
        permissions=frozenset(),
    )
    common_with_cache_perms = PermissionSnapshot(
        binding=IdentityBinding.build(common_session),
        revision="1:1",
        roles=frozenset({"common"}),
        permissions=frozenset(
            {"infra:cache:get-monitor-info", "infra:cache:get-names", "infra:cache:delete"}
        ),
    )

    for (method, path), expected_permissions in CACHE_ROUTE_PERMISSIONS.items():
        declared = policy(method, path)
        await security._check_policy(owner_session, declared, snapshot=owner_snapshot)

        with pytest.raises(SecurityException) as missing_perm:
            await security._check_policy(owner_session, declared, snapshot=super_without_perm)
        assert missing_perm.value.error_code is SecurityErrorCodes.DENIED, f"{method} {path}"

        if expected_permissions == ("infra:cache:get-names",):
            await security._check_policy(owner_session, declared, snapshot=super_query_only)
        else:
            with pytest.raises(SecurityException) as delete_denied:
                await security._check_policy(owner_session, declared, snapshot=super_query_only)
            assert delete_denied.value.error_code is SecurityErrorCodes.DENIED, f"{method} {path}"

        for denied_snapshot in (common_snapshot, common_with_cache_perms):
            with pytest.raises(SecurityException) as denied:
                await security._check_policy(common_session, declared, snapshot=denied_snapshot)
            assert denied.value.error_code is SecurityErrorCodes.DENIED, f"{method} {path}"


@pytest.mark.parametrize("dialect", DIALECTS)
def test_redis_cache_menu_seeds_contain_query_and_delete_actions(dialect):
    """七种数据库的 infra 菜单种子均包含 Redis 监控与缓存的查询/删除按钮权限行。"""
    sql = (SQL_ROOT / dialect / "infra/02_system_menu_data_infra.sql").read_text(encoding="utf-8")
    assert "10000000100722" in sql and "'infra:cache:get-monitor-info'" in sql
    assert "10000000100732" in sql and "'infra:cache:get-names'" in sql
    assert "10000000100733" in sql and "'infra:cache:delete'" in sql


def test_app_infra_file_routes_declare_member_and_public_policies():
    """会员上传与公开读取走各自的路由和身份策略。"""
    actual_app_routes = {
        (method, path) for method, path in ROUTES if path.startswith("/app-api/infra/")
    }
    assert actual_app_routes == {
        ("POST", "/app-api/infra/file/avatar-upload"),
    }
    upload_policy = getattr(
        ROUTES[("POST", "/app-api/infra/file/avatar-upload")], RoutePolicy.ATTRIBUTE
    )
    assert upload_policy == RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    read_policy = policy("GET", "/file/{config_id}/get/{path:path}")
    assert read_policy == RoutePolicy.public()

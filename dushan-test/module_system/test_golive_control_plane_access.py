from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.routing import APIRoute, _iter_routes_with_context

from framework.starter_security.core.security_service import SecurityService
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
from module_infra.router import routers as infra_routers
from module_system.router import admin_router_main as system_router
from module_system.service.permission.system_access_policy_service_impl import (
    SystemAccessPolicyServiceImpl,
)

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
SQL_ROOT = ROOT / "dushan-backend/sql"


def _collect_routes():
    routes = {}
    for router in (system_router, *infra_routers):
        for route, context in _iter_routes_with_context(router.routes):
            if not isinstance(route, APIRoute):
                continue
            path = context.path if context else route.path
            for method in route.methods:
                routes[(method, path)] = getattr(route.endpoint, RoutePolicy.ATTRIBUTE)
    return routes


ROUTES = _collect_routes()

SUPER_ADMIN_ONLY_PREFIXES = (
    "/admin-api/system/mail/account/",
    "/admin-api/system/mail/template/",
    "/admin-api/system/oauth2/client/",
    "/admin-api/infra/data-source/",
    "/admin-api/infra/codegen/",
    "/admin-api/infra/mq/",
    "/admin-api/infra/server/",
    "/admin-api/infra/cache/",
)

READONLY_EXEMPTIONS = frozenset(
    {
        ("GET", "/admin-api/system/dict/type/simple-list"),
        ("GET", "/admin-api/system/dict/data/simple-list"),
        ("GET", "/admin-api/system/permission/menu/simple-list"),
    }
)

SUPER_ADMIN_EXCEPT_EXEMPTIONS_PREFIXES = (
    "/admin-api/system/dict/type/",
    "/admin-api/system/dict/data/",
    "/admin-api/system/permission/menu/",
)

MONITOR_SOCKET_POLICIES = (
    ("CacheMonitorMessageHandler", CacheMonitorMessageHandler.__socket_handler__.policy),
    ("ServerMonitorMessageHandler", ServerMonitorMessageHandler.__socket_handler__.policy),
    ("ServerUsageMessageHandler", ServerUsageMessageHandler.__socket_handler__.policy),
    ("CacheMonitorMessageEvent", CacheMonitorMessageEvent.__socket_event__.policy),
    ("ServerMonitorMessageEvent", ServerMonitorMessageEvent.__socket_event__.policy),
    ("ServerUsageMessageEvent", ServerUsageMessageEvent.__socket_event__.policy),
)


def _session(*, account_id: str) -> LoginSession:
    return LoginSession(
        application_id="dushan-ai-native",
        domain="admin",
        token_digest="a" * 64,
        session_id="1",
        family_id="fam-1",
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


def _load_seeded_menus():
    menus = []
    for rel in (
        "mysql/system/03_system_menu_data_system.sql",
        "mysql/infra/02_system_menu_data_infra.sql",
        "mysql/member/03_system_menu_data_member.sql",
        "mysql/crm/03_system_menu_data_crm.sql",
        "mysql/im/03_system_menu_data_im.sql",
        "mysql/pay/03_system_menu_data_pay.sql",
        "mysql/product/03_system_menu_data_product.sql",
        "mysql/trade/01_trade_data.sql",
        "mysql/ai/03_system_menu_data_ai.sql",
    ):
        text = (SQL_ROOT / rel).read_text(encoding="utf-8")
        for line in text.splitlines():
            match = re.match(
                r"^\((\d+),\s*'([^']*)',\s*'([^']*)',\s*\d+,\s*(\d+),\s*'([^']*)',\s*(?:'[^']*'|NULL),\s*(?:'([^']*)'|NULL)",
                line.strip(),
            )
            if match:
                menus.append(
                    SimpleNamespace(
                        id=int(match.group(1)),
                        name=match.group(2),
                        permission=match.group(3),
                        parent_id=int(match.group(4)),
                        component=match.group(6) or "",
                    )
                )
    return menus


def test_global_control_plane_routes_require_super_admin_and_mail_simple_list_permissions():
    """全局控制面及监控接口均限定 super_admin，字典与菜单保留只读 simple-list。"""
    checked = 0
    for (method, path), policy in ROUTES.items():
        if path.startswith(SUPER_ADMIN_ONLY_PREFIXES):
            checked += 1
            assert "super_admin" in policy.roles, f"{method} {path} 缺少 super_admin 角色限制"
            assert policy.realm is SecurityRealm.ACCOUNT
        elif path.startswith(SUPER_ADMIN_EXCEPT_EXEMPTIONS_PREFIXES):
            checked += 1
            if (method, path) in READONLY_EXEMPTIONS:
                assert "super_admin" not in policy.roles, f"{method} {path} 应保留给普通用户只读"
            else:
                assert "super_admin" in policy.roles, f"{method} {path} 缺少 super_admin 角色限制"

    assert checked > 60
    assert ROUTES[("GET", "/admin-api/system/mail/account/simple-list")].permissions == (
        "system:mail:account:query",
    )
    assert ROUTES[("GET", "/admin-api/system/mail/template/simple-list")].permissions == (
        "system:mail:template:query",
    )


def test_monitor_websocket_handlers_and_events_require_super_admin():
    """服务器监控与 Redis 缓存监控 WebSocket 处理器和事件均限定 super_admin。"""
    for name, policy in MONITOR_SOCKET_POLICIES:
        assert "super_admin" in policy.roles, f"{name} 缺少 super_admin 角色限制"
        assert policy.realm is SecurityRealm.ACCOUNT


async def test_authorization_rejects_ordinary_role_and_allows_super_admin():
    """普通角色持有全部操作码也只能读取精简列表。"""
    security = _security_service()
    ordinary = _session(account_id="2001")
    super_admin = _session(account_id="10100000010001")

    target_policies = [
        (f"{method} {path}", policy)
        for (method, path), policy in ROUTES.items()
        if path.startswith(SUPER_ADMIN_ONLY_PREFIXES)
        or (
            path.startswith(SUPER_ADMIN_EXCEPT_EXEMPTIONS_PREFIXES)
            and (method, path) not in READONLY_EXEMPTIONS
        )
    ] + list(MONITOR_SOCKET_POLICIES)

    for action in ("assign-role-menu", "assign-role-data-scope", "assign-user-role"):
        path = f"/admin-api/system/permission/{action}"
        policy = ROUTES[("POST", path)]
        assert policy.permissions == (f"system:permission:{action}",)
        assert policy.roles == ("super_admin",)
        assert policy.realm is SecurityRealm.ACCOUNT
        target_policies.append((path, policy))

    all_permissions = frozenset(
        perm for _, policy in target_policies for perm in policy.permissions
    )
    ordinary_snapshot = PermissionSnapshot(
        binding="admin:2001",
        revision="1:1",
        roles=frozenset({"common"}),
        permissions=all_permissions,
    )
    owner_snapshot = PermissionSnapshot(
        binding="admin:10100000010001",
        revision="1:1",
        roles=frozenset({"super_admin"}),
        permissions=all_permissions,
    )

    for label, policy in target_policies:
        with pytest.raises(SecurityException) as denied:
            await security._check_policy(ordinary, policy, snapshot=ordinary_snapshot)
        assert denied.value.error_code == SecurityErrorCodes.DENIED, label

        await security._check_policy(super_admin, policy, snapshot=owner_snapshot)

    for method, path in (
        ("GET", "/admin-api/system/dict/type/simple-list"),
        ("GET", "/admin-api/system/dict/data/simple-list"),
    ):
        await security._check_policy(
            ordinary,
            ROUTES[(method, path)],
            snapshot=PermissionSnapshot(
                binding="admin:2001",
                revision="1:1",
                roles=frozenset({"common"}),
                permissions=frozenset(),
            ),
        )


async def test_access_policy_excludes_control_plane_menus_for_non_owner():
    """普通用户的可分配菜单不含控制面入口，业务查询仍可分配。"""
    menus = _load_seeded_menus()
    menu_by_id = {menu.id: menu for menu in menus}

    forbidden_prefixes = (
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
    forbidden_components = {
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

    policy_svc = SystemAccessPolicyServiceImpl()
    policy_svc.settings = SimpleNamespace(owner_user_id="10100000010001")
    policy_svc.menus = SimpleNamespace(select_list=AsyncMock(return_value=menus))
    ordinary_ids = await policy_svc.delegatable_menu_ids()
    ordinary_perms = {
        menu_by_id[mid].permission for mid in ordinary_ids if menu_by_id[mid].permission
    }
    ordinary_comps = {
        menu_by_id[mid].component for mid in ordinary_ids if menu_by_id[mid].component
    }
    # 可按功能委派，不代表初装时已向非所有者授予。
    assert {
        f"pay/{name}/index"
        for name in ("app", "channel", "order", "refund", "notice", "demo-order")
    } <= ordinary_comps
    assert len([code for code in ordinary_perms if code.startswith("pay:")]) == 20
    assert {
        f"product/{name}/index" for name in ("category", "brand", "property", "spu")
    } <= ordinary_comps
    assert len([code for code in ordinary_perms if code.startswith("product:")]) == 17
    assert {"trade/order/index", "trade/refund/index"} <= ordinary_comps
    assert len([code for code in ordinary_perms if code.startswith("trade:")]) == 9
    assert "ai/chat/index" in ordinary_comps
    assert "ai:chat:query" in ordinary_perms
    assert "im/chat/index" in ordinary_comps
    assert "im:chat:use" in ordinary_perms
    assert "im/config/index" in ordinary_comps
    assert {"im:config:query", "im:config:save"} <= ordinary_perms
    assert {
        f"bpm/{page}/index" for page in ("todo", "done", "mine", "cc", "rule")
    } <= ordinary_comps
    assert len([p for p in ordinary_perms if p.startswith("bpm:")]) == 9
    assert "crm/customer/index" in ordinary_comps
    assert len([p for p in ordinary_perms if p.startswith("crm:")]) == 11
    assert not [p for p in ordinary_perms if p.startswith(forbidden_prefixes)]
    assert not ordinary_comps.intersection(forbidden_components)
    assert not ordinary_perms.intersection(
        {
            "system:permission:assign-role-menu",
            "system:permission:assign-role-data-scope",
            "system:permission:assign-user-role",
        }
    )

    assert {
        "system:user:query",
        "system:mail:log:query",
        "system:oauth2:token:page",
        "infra:file:query",
        "infra:online:list",
        "member:user:query",
        "member:segment:query",
    }.issubset(ordinary_perms)

    assert policy_svc.is_owner(10100000010001) is True
    assert policy_svc.is_owner(2001) is False
    assert ordinary_ids < {menu.id for menu in menus}

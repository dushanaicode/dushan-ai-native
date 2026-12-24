from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
import yaml
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, insert

from fixtures.config_factory import ConfigFactory
from framework.common.enums import BuiltinTypeEnum, StatusEnum, UserTypeEnum
from framework.starter_data_permission.public import DataScope
from framework.starter_database.public import SessionProvider
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.definitions.constants.security_error_codes import (
    SecurityErrorCodes,
)
from framework.starter_security.integration.security_access import SecurityAccess
from framework.starter_security.spi.public_request_context_provider import (
    PublicRequestContextProvider,
)
from framework.starter_security.spi.request_access_provider import RequestAccessProvider
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.router import routers as member_routers
from module_system.dal.cache.oauth2.oauth2_access_token_redis_dao import (
    OAuth2AccessTokenRedisDAO,
)
from module_system.dal.dataobject.dept.dept_do import DeptDO
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
from module_system.dal.dataobject.permission.authorization_revision_do import (
    AuthorizationRevisionDO,
)
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.dal.dataobject.permission.role_do import RoleDO
from module_system.dal.dataobject.permission.role_menu_do import RoleMenuDO
from module_system.dal.dataobject.permission.user_role_do import UserRoleDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit

CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def selector_env(tmp_path_factory):
    """装配真实四模块安全与数据权限链路，用于验证管理端选会员接口行为。"""
    tmp_path = tmp_path_factory.mktemp("member-simple-selector")
    db_file = (tmp_path / "selector.db").as_posix()
    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system", "infra", "member"]
    values["server"]["reload"] = False
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    values["banner"]["enabled"] = False
    models = values["config"]["models"]
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        slow_query_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=958,
        sources=[
            dict(
                name="primary",
                url=f"sqlite+aiosqlite:///{db_file}",
                role="primary",
                weight=100,
                pool=None,
                tls=None,
            )
        ],
    )
    models["security"].update(
        enabled=True,
        permission_cache_enabled=False,
        bizlog_enabled=False,
        domains=["admin", "member"],
        default_domain="admin",
    )
    models["data_permission"].update(enabled=True, cache_enabled=False)
    models["cache"].update(enabled=False)
    models["protection"].update(enabled=False)
    models["ip"].update(enabled=False)
    models["system"].update(
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
        refresh_cookie_secure=False,
        allowed_origins=["http://testserver"],
    )
    models["member_auth"].update(refresh_cookie_secure=False)
    (tmp_path / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )

    selected_steps = tuple(
        step
        for step in APP_BOOTSTRAP_STEPS
        if step.name
        in {
            "配置绑定",
            "Loguru 日志",
            "模块定义与国际化",
            "地区与 IP 资源",
            "数据库资源",
            "数据权限",
            "本站安全资源",
        }
    )
    runtime_app = StarterServer.create_app(
        base_dir=tmp_path, app_env="dev", environ={}, steps=selected_steps
    )
    do_models = (
        DeptDO,
        AdminUserDO,
        RoleDO,
        UserRoleDO,
        MenuDO,
        RoleMenuDO,
        AuthorizationRevisionDO,
        OAuth2ClientDO,
        OAuth2RefreshTokenDO,
        OAuth2AccessTokenDO,
        MemberLevelDO,
        MemberUserDO,
    )

    async with runtime_app.router.lifespan_context(runtime_app):
        application = runtime_app.state.application_context
        container = application.container

        with application.execution():
            security = container.get(SecurityService)
            public_contexts = container.get(PublicRequestContextProvider)
            request_access = container.get(RequestAccessProvider)
            session_provider = container.get(SessionProvider)
            token_cache_dao = container.get(OAuth2AccessTokenRedisDAO)
            token_cache_dao.delete_many = AsyncMock(return_value=0)
            token_cache_dao.cache_token = AsyncMock(return_value=None)

            app_id = security.settings.application_id
            now = _utc_now()
            expires = now + timedelta(hours=2)

            entry = session_provider._transactions.registry.acquire(readonly=False)
            try:

                @event.listens_for(entry.engine.sync_engine, "connect")
                def _enable_fk(dbapi_conn, _):
                    cursor = dbapi_conn.cursor()
                    cursor.execute("PRAGMA foreign_keys=ON")
                    cursor.close()

                async with entry.engine.begin() as conn:
                    await conn.run_sync(
                        lambda sync_conn: MemberUserDO.metadata.create_all(
                            sync_conn, tables=[cls.__table__ for cls in do_models]
                        )
                    )
                    await conn.execute(
                        insert(AuthorizationRevisionDO).values(
                            id=1, revision=1, create_time=now, update_time=now, deleted=False
                        )
                    )
                    await conn.execute(
                        insert(DeptDO).values(
                            {
                                "id": 10,
                                "name": "运营部",
                                "parent_id": 0,
                                "sort": 1,
                                "status": StatusEnum.ENABLE.code,
                                "create_time": now,
                                "update_time": now,
                                "deleted": False,
                            }
                        )
                    )
                    await conn.execute(
                        insert(OAuth2ClientDO).values(
                            {
                                "id": 102,
                                "client_id": "default",
                                "secret": "admin-secret",
                                "name": "管理端",
                                "logo": "https://cdn.example.test/admin.png",
                                "status": StatusEnum.ENABLE.code,
                                "user_type": UserTypeEnum.ADMIN.code,
                                "access_token_validity_seconds": 1800,
                                "refresh_token_validity_seconds": 86400,
                                "redirect_uris": ["https://admin.example.test/cb"],
                                "authorized_grant_types": ["password", "refresh_token"],
                                "scopes": [],
                                "credential_revision": 1,
                                "create_time": now,
                                "update_time": now,
                                "deleted": False,
                            }
                        )
                    )
                    await conn.execute(
                        insert(MenuDO).values(
                            [
                                {
                                    "id": 5001,
                                    "name": "会员查询",
                                    "permission": "member:user:query",
                                    "kind": "action",
                                    "data_permission": False,
                                    "sort": 1,
                                    "parent_id": 0,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 5002,
                                    "name": "通知推送",
                                    "permission": "system:notification:send",
                                    "kind": "action",
                                    "data_permission": False,
                                    "sort": 2,
                                    "parent_id": 0,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 5003,
                                    "name": "地区查询",
                                    "permission": "system:area:query",
                                    "kind": "action",
                                    "data_permission": False,
                                    "sort": 3,
                                    "parent_id": 0,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(AdminUserDO).values(
                            [
                                {
                                    "id": 100,
                                    "username": "admin_query",
                                    "password": "hashed-password",
                                    "nickname": "会员查询管理员",
                                    "dept_id": 10,
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "authorization_revision": 1,
                                    "post_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 101,
                                    "username": "admin_notify",
                                    "password": "hashed-password",
                                    "nickname": "通知推送员",
                                    "dept_id": 10,
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "authorization_revision": 1,
                                    "post_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 102,
                                    "username": "admin_noperm",
                                    "password": "hashed-password",
                                    "nickname": "无权管理员",
                                    "dept_id": 10,
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "authorization_revision": 1,
                                    "post_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(RoleDO).values(
                            [
                                {
                                    "id": 6001,
                                    "name": "会员查询角色",
                                    "code": "member_viewer",
                                    "sort": 1,
                                    "data_scope": DataScope.ALL.code,
                                    "data_scope_dept_ids": [],
                                    "builtin": BuiltinTypeEnum.CUSTOM.code,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6002,
                                    "name": "仅通知推送角色",
                                    "code": "notify_sender",
                                    "sort": 2,
                                    "data_scope": DataScope.DEPT_ONLY.code,
                                    "data_scope_dept_ids": [],
                                    "builtin": BuiltinTypeEnum.CUSTOM.code,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6003,
                                    "name": "无权角色",
                                    "code": "area_only",
                                    "sort": 3,
                                    "data_scope": DataScope.ALL.code,
                                    "data_scope_dept_ids": [],
                                    "builtin": BuiltinTypeEnum.CUSTOM.code,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(RoleMenuDO).values(
                            [
                                {
                                    "id": 6101,
                                    "role_id": 6001,
                                    "menu_id": 5001,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6102,
                                    "role_id": 6002,
                                    "menu_id": 5002,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6103,
                                    "role_id": 6003,
                                    "menu_id": 5003,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(UserRoleDO).values(
                            [
                                {
                                    "id": 6201,
                                    "user_id": 100,
                                    "role_id": 6001,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6202,
                                    "user_id": 101,
                                    "role_id": 6002,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6203,
                                    "user_id": 102,
                                    "role_id": 6003,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(MemberUserDO).values(
                            [
                                {
                                    "id": 201,
                                    "mobile": "13874295678",
                                    "nickname": "会员甲",
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "point": 0,
                                    "experience": 0,
                                    "tag_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 202,
                                    "mobile": "13922223333",
                                    "nickname": "VIP1387用户",
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "point": 0,
                                    "experience": 0,
                                    "tag_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 203,
                                    "mobile": "13933334444",
                                    "nickname": "历史禁用会员",
                                    "status": StatusEnum.DISABLE.code,
                                    "credential_revision": 1,
                                    "point": 0,
                                    "experience": 0,
                                    "tag_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 301,
                                    "mobile": "13755556666",
                                    "nickname": "会员丙",
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "point": 0,
                                    "experience": 0,
                                    "tag_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )

                    raw_tokens = {
                        "admin_query": "A-100-QUERY-" + "a" * 30,
                        "admin_notify": "A-101-NOTIFY-" + "b" * 30,
                        "admin_noperm": "A-102-NOPERM-" + "c" * 30,
                    }
                    await conn.execute(
                        insert(OAuth2AccessTokenDO).values(
                            [
                                {
                                    "id": 8301,
                                    "application_id": app_id,
                                    "domain": "admin",
                                    "token_digest": OpaqueToken.digest(raw_tokens["admin_query"]),
                                    "family_id": "fam-8301",
                                    "user_id": 100,
                                    "user_type": UserTypeEnum.ADMIN.code,
                                    "user_info": {"user_agent": CHROME_UA, "ipaddr": "10.0.1.10"},
                                    "client_id": "default",
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "revoked": False,
                                    "expires_time": expires,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 8302,
                                    "application_id": app_id,
                                    "domain": "admin",
                                    "token_digest": OpaqueToken.digest(raw_tokens["admin_notify"]),
                                    "family_id": "fam-8302",
                                    "user_id": 101,
                                    "user_type": UserTypeEnum.ADMIN.code,
                                    "user_info": {"user_agent": CHROME_UA, "ipaddr": "10.0.1.11"},
                                    "client_id": "default",
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "revoked": False,
                                    "expires_time": expires,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 8303,
                                    "application_id": app_id,
                                    "domain": "admin",
                                    "token_digest": OpaqueToken.digest(raw_tokens["admin_noperm"]),
                                    "family_id": "fam-8303",
                                    "user_id": 102,
                                    "user_type": UserTypeEnum.ADMIN.code,
                                    "user_info": {"user_agent": CHROME_UA, "ipaddr": "10.0.1.12"},
                                    "client_id": "default",
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "revoked": False,
                                    "expires_time": expires,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
            finally:
                entry.release()

            http_app = FastAPI()
            http_app.state.security = security
            http_app.state.application_context = application
            http_app.state.protection = SimpleNamespace(
                rate_limiter=SimpleNamespace(
                    acquire=AsyncMock(return_value=SimpleNamespace(allowed=True, retry_after=0))
                )
            )
            http_app.state.web_trusted_proxies = ()
            http_app.state.web_logging_owner = None
            GlobalExceptionHandler().register(http_app)

            @http_app.middleware("http")
            async def _bind_execution(request: Request, call_next):
                with application.execution():
                    return await call_next(request)

            http_app.add_middleware(RequestContextMiddleware, access_log_enabled=False)

            access_guard = SecurityAccess(
                public_contexts=public_contexts,
                service=security,
                request_access=request_access,
            )
            registrar = RouteRegistrar(http_app, access_provider=access_guard)
            registrar.policy_validator = access_guard.validate_policy
            registrar.public_context_parameters = public_contexts.parameters
            for router in member_routers:
                registrar.include(RouterRegistration(router=router))
            registrar.seal()

            async with AsyncClient(
                transport=ASGITransport(app=http_app, raise_app_exceptions=False),
                base_url="http://testserver",
            ) as client:
                yield SimpleNamespace(client=client, tokens=raw_tokens)


@pytest.mark.asyncio(loop_scope="module")
async def test_simple_member_page_blocks_mobile_substring_oracle(selector_env):
    """仅持 system:notification:send 时，不得通过 keyword 子串搜索逐位还原脱敏手机号。"""
    headers = _auth(selector_env.tokens["admin_notify"])
    initial = await selector_env.client.get(
        "/admin-api/member/user/simple-page",
        params={"keyword": "会员甲", "page": 1, "pageSize": 10},
        headers=headers,
    )
    assert initial.status_code == 200
    assert initial.json()["code"] == 0
    assert len(initial.json()["data"]["items"]) == 1
    item = initial.json()["data"]["items"][0]
    assert item["id"] == "201"
    assert item["mobile"] == "138****5678"

    prefix = item["mobile"][:3]
    suffix = item["mobile"][-4:]
    queries = 0
    for _ in range(4):
        for digit in "0123456789":
            queries += 1
            probe = await selector_env.client.get(
                "/admin-api/member/user/simple-page",
                params={"keyword": prefix + digit, "page": 1, "pageSize": 10},
                headers=headers,
            )
            assert probe.status_code == 200
            ids = [row["id"] for row in probe.json()["data"]["items"]]
            if item["id"] in ids:
                prefix += digit
                break
    recovered = prefix + suffix
    assert recovered != "13874295678", (
        f"仅持 system:notification:send 在 {queries} 次查询内完整还原了脱敏手机号：{recovered}"
    )

    # 任意非完整 11 位手机号子串均不得命中会员甲的手机号
    for partial in ("138742", "7429", "5678", "1387429567", "138742956789", "138****5678"):
        partial_resp = await selector_env.client.get(
            "/admin-api/member/user/simple-page",
            params={"keyword": partial, "page": 1, "pageSize": 10},
            headers=headers,
        )
        assert partial_resp.status_code == 200
        assert partial_resp.json()["data"]["items"] == [], partial


@pytest.mark.asyncio(loop_scope="module")
async def test_simple_member_page_matches_nickname_contains_and_full_mobile_exact(selector_env):
    """昵称照旧包含匹配，手机号仅支持完整 11 位精确匹配，响应手机号脱敏与权限保持不变。"""
    notify_headers = _auth(selector_env.tokens["admin_notify"])
    query_headers = _auth(selector_env.tokens["admin_query"])
    noperm_headers = _auth(selector_env.tokens["admin_noperm"])

    # 完整 11 位手机号（含首尾空白）可精确命中并脱敏返回
    for keyword in ("13874295678", "  13874295678  "):
        exact_resp = await selector_env.client.get(
            "/admin-api/member/user/simple-page",
            params={"keyword": keyword, "page": 1, "pageSize": 10},
            headers=notify_headers,
        )
        assert exact_resp.status_code == 200
        body = exact_resp.json()
        assert body["code"] == 0
        assert body["data"]["items"] == [
            {
                "id": "201",
                "nickname": "会员甲",
                "mobile": "138****5678",
                "status": StatusEnum.ENABLE.code,
            }
        ]

    # 数字片段命中昵称包含该片段的会员，不命中仅手机号包含该片段的会员
    mixed_resp = await selector_env.client.get(
        "/admin-api/member/user/simple-page",
        params={"keyword": "1387", "page": 1, "pageSize": 10},
        headers=query_headers,
    )
    assert mixed_resp.status_code == 200
    assert [row["id"] for row in mixed_resp.json()["data"]["items"]] == ["202"]

    # 无权管理员仍被拒绝（真实 GlobalExceptionHandler 返回 HTTP 200 + DENIED 业务码）
    denied = await selector_env.client.get(
        "/admin-api/member/user/simple-page",
        params={"keyword": "13874295678", "page": 1, "pageSize": 10},
        headers=noperm_headers,
    )
    assert denied.status_code == 200
    assert denied.json()["code"] == SecurityErrorCodes.DENIED.code
    assert denied.json()["data"] is None


@pytest.mark.asyncio(loop_scope="module")
async def test_simple_member_page_returns_enabled_only_while_list_by_ids_keeps_disabled_with_status(
    selector_env,
):
    """选会员分页仅返回启用会员，按编号回显保留全部状态并带 status 字段。"""
    headers = _auth(selector_env.tokens["admin_notify"])

    # 无关键词分页仅返回启用会员，排除已禁用会员 203
    all_page = await selector_env.client.get(
        "/admin-api/member/user/simple-page",
        params={"page": 1, "pageSize": 10},
        headers=headers,
    )
    assert all_page.status_code == 200
    all_data = all_page.json()["data"]
    assert all_data["total"] == 3
    assert [row["id"] for row in all_data["items"]] == ["301", "202", "201"]
    assert all(row["status"] == StatusEnum.ENABLE.code for row in all_data["items"])

    # 按禁用会员的昵称或完整 11 位手机号查询 simple-page 均不返回
    for keyword in ("历史禁用会员", "13933334444"):
        disabled_page = await selector_env.client.get(
            "/admin-api/member/user/simple-page",
            params={"keyword": keyword, "page": 1, "pageSize": 10},
            headers=headers,
        )
        assert disabled_page.status_code == 200
        assert disabled_page.json()["data"]["total"] == 0
        assert disabled_page.json()["data"]["items"] == []

    # 按编号回显接口照旧返回已禁用会员（含 status 字段）
    echo_resp = await selector_env.client.get(
        "/admin-api/member/user/simple-list-by-ids",
        params=[("ids", "201"), ("ids", "203"), ("ids", "301")],
        headers=headers,
    )
    assert echo_resp.status_code == 200
    echo_body = echo_resp.json()
    assert echo_body["code"] == 0
    by_id = {row["id"]: row for row in echo_body["data"]}
    assert set(by_id) == {"201", "203", "301"}
    assert by_id["201"] == {
        "id": "201",
        "nickname": "会员甲",
        "mobile": "138****5678",
        "status": StatusEnum.ENABLE.code,
    }
    assert by_id["203"] == {
        "id": "203",
        "nickname": "历史禁用会员",
        "mobile": "139****4444",
        "status": StatusEnum.DISABLE.code,
    }
    assert by_id["301"] == {
        "id": "301",
        "nickname": "会员丙",
        "mobile": "137****6666",
        "status": StatusEnum.ENABLE.code,
    }

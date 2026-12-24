import os
import secrets
from pathlib import Path
from uuid import uuid4

import bcrypt
import pytest
import pytest_asyncio
import yaml
from httpx import ASGITransport, AsyncClient

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import bind_application_database, owned_mysql_checkout
from fixtures.http_route_coverage import HttpRouteCoverage
from fixtures.resource_ownership import (
    install_test_binding_middleware,
    owned_mysql_database,
)


@pytest.fixture
def english_system_translator():
    """在直接调用服务的测试中绑定英文请求，读取产品实际语言资源。"""
    from starlette.requests import HTTPConnection

    from framework.starter_i18n.config.i18n_options import I18nOptions
    from framework.starter_i18n.starter.i18n_starter import I18nStarter
    from framework.starter_web.public import RequestContext

    options = ConfigFactory.build(
        I18nOptions,
        "i18n",
        resource_roots=[dict(path="module_system/definitions/i18n", scope="system", required=True)],
    )
    translator = I18nStarter.initialize(
        options, base_dir=Path(__file__).resolve().parents[2] / "dushan-backend"
    )
    connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"en-US")]})
    with RequestContext.bind(connection, "system-i18n", "127.0.0.1"):
        yield translator


def _initialize_system_test_credentials(connection) -> dict[str, str]:
    """在系统模块独立测试库显式初始化随机管理员口令与内置 default 客户端密钥。"""
    admin_password = "Aa9!" + secrets.token_urlsafe(9)
    admin_hash = bcrypt.hashpw(admin_password.encode(), bcrypt.gensalt(rounds=12)).decode()
    default_client_secret = "Aa9!" + secrets.token_hex(30)
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE system_users SET password=%s, must_change_password=0, status=1 "
            "WHERE id=10100000010001 AND status=0 AND password='!UNINITIALIZED!' AND deleted=0",
            (admin_hash,),
        )
        assert cursor.rowcount == 1
        cursor.execute(
            "UPDATE system_oauth2_client SET secret=%s, status=1 "
            "WHERE client_id='default' AND status=0 AND secret='!UNINITIALIZED!' AND deleted=0",
            (default_client_secret,),
        )
        assert cursor.rowcount == 1
    return {
        "admin_username": "admin",
        "admin_password": admin_password,
        "default_client_id": "default",
        "default_client_secret": default_client_secret,
    }


@pytest.fixture(scope="module")
def system_database():
    root = Path(__file__).resolve().parents[2]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL/Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")
    sql_files = sorted((root / "dushan-backend/sql/mysql/system").glob("*.sql"))
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="system_",
        purpose="module_system",
        repo_root=root,
        sql_files=sql_files,
        include_redis_db=0,
    ) as handle:
        handle.credentials = _initialize_system_test_credentials(handle[2])
        yield handle


@pytest.fixture(scope="module")
def system_test_credentials(system_database):
    return system_database.credentials


@pytest.fixture(scope="module")
def sms_captcha_overrides():
    return {}


@pytest.fixture(scope="module")
def user_register_enabled():
    return True


@pytest.fixture(scope="module")
def auth_enabled():
    return False


@pytest.fixture(scope="module", params=[True])
def qr_login_enabled(request):
    return request.param


@pytest.fixture(scope="module")
def system_routers():
    return ()


@pytest.fixture(scope="module")
def system_allowed_origins():
    return ["http://testserver"]


@pytest.fixture(scope="module")
def system_settings_overrides():
    return {}


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def system_app(
    system_database,
    tmp_path_factory,
    sms_captcha_overrides,
    system_allowed_origins,
    system_settings_overrides,
    user_register_enabled,
    auth_enabled,
    qr_login_enabled,
):
    from server.starter_server import StarterServer

    resources, name, _ = system_database
    values = ConfigFactory.values()
    folder = tmp_path_factory.mktemp("system-config")
    values["modules"]["enabled"] = ["framework", "system"]
    values["server"]["reload"] = False
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    models = values["config"]["models"]
    models["sms_captcha"].update(sms_captcha_overrides)
    models["auth"]["enabled"] = auth_enabled
    models["qr_login"]["enabled"] = qr_login_enabled
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=913,
        sources=[
            dict(
                name="primary",
                url=f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{name}?charset=utf8mb4",
                role="primary",
                weight=100,
                pool=None,
                tls=None,
            )
        ],
    )
    models["cache"].update(enabled=True, host="127.0.0.1", port=resources["redis_port"])
    models["security"].update(enabled=True, permission_cache_enabled=True, bizlog_enabled=True)
    values["expression"]["enabled"] = True
    models["data_permission"].update(enabled=True, cache_enabled=True)
    models["protection"]["enabled"] = True
    models["system"].update(
        user_register_enabled=user_register_enabled,
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
        refresh_cookie_secure=False,
        allowed_origins=system_allowed_origins,
    )
    models["system"].update(system_settings_overrides)
    values["page"]["fetch_all_enabled"] = True
    (folder / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    app = StarterServer.create_app(base_dir=folder, app_env="dev", environ={})
    app.state.test_credentials = system_database.credentials
    instance_token = uuid4().hex
    install_test_binding_middleware(
        app,
        binding_provider=lambda: {
            "instanceToken": instance_token,
            "resourceRunId": resources["run_id"],
            "resourceRoot": resources["resource_root"],
            "database": name,
            "mysqlPort": resources["mysql_port"],
            "redisPort": resources["redis_port"],
            "redisRunId": resources["redis_run_id"],
            "redisDb": 0,
            "lockHeld": system_database.lease.is_held(),
        },
    )
    app.add_middleware(HttpRouteCoverage)
    bind_application_database(app, owned_mysql_checkout(resources, name))
    async with app.router.lifespan_context(app):
        HttpRouteCoverage.register(app)
        yield app


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def admin_client(system_app):
    async with AsyncClient(
        transport=ASGITransport(app=system_app), base_url="http://testserver"
    ) as client:
        result = (
            await client.post(
                "/admin-api/system/auth/login",
                json={
                    "username": system_app.state.test_credentials["admin_username"],
                    "password": system_app.state.test_credentials["admin_password"],
                },
            )
        ).json()
        assert result["code"] == 0, result
        client.headers["Authorization"] = "Bearer " + result["data"]["accessToken"]
        yield client


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def sqlite_auth_app(tmp_path_factory, system_routers):
    """通过真实认证、数据权限和 HTTP 路由验证凭据，缓存与限流不依赖外部服务。"""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from fastapi import FastAPI, Request

    from framework.starter_database.public import SessionProvider
    from framework.starter_security.core.security_service import SecurityService
    from framework.starter_security.integration.security_access import SecurityAccess
    from framework.starter_security.spi.public_request_context_provider import (
        PublicRequestContextProvider,
    )
    from framework.starter_security.spi.request_access_provider import RequestAccessProvider
    from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
    from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
    from framework.starter_web.routing.route_registrar import RouteRegistrar
    from framework.starter_web.routing.router_registration import RouterRegistration
    from module_system.dal.cache.oauth2.oauth2_access_token_redis_dao import (
        OAuth2AccessTokenRedisDAO,
    )
    from module_system.router import routers
    from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
    from server.starter_server import StarterServer

    tmp_path = tmp_path_factory.mktemp("auth")
    db_file = (tmp_path / "auth.db").as_posix()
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
            for router in (*routers, *system_routers):
                registrar.include(RouterRegistration(router=router))
            registrar.seal()

            async with AsyncClient(
                transport=ASGITransport(app=http_app, raise_app_exceptions=False),
                base_url="http://testserver",
            ) as client:
                yield SimpleNamespace(
                    client=client, application=application, session_provider=session_provider
                )

import asyncio
import importlib.util
import os
import secrets
from pathlib import Path
from uuid import uuid4

import bcrypt
import pytest
import pytest_asyncio
import yaml

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import bind_application_database, owned_mysql_checkout
from fixtures.http_route_coverage import HttpRouteCoverage
from fixtures.resource_ownership import owned_mysql_database


def _load_prepare(root: Path):
    spec = importlib.util.spec_from_file_location(
        "docker_prepare_member", root / "docker/prepare.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Prepare


def _initialize_member_test_credentials(root: Path, connection) -> dict[str, str]:
    """装载全部 12 份 SQL 后通过部署初始化入口激活主管理员与两个内置客户端。"""
    prepare = _load_prepare(root)
    admin_password = "Aa9!" + secrets.token_urlsafe(9)
    admin_hash = bcrypt.hashpw(admin_password.encode(), bcrypt.gensalt(rounds=12)).decode()
    default_client_secret = prepare.generate_client_secret()
    member_client_secret = prepare.generate_client_secret()
    prepare.apply_bootstrap(
        connection,
        dialect="mysql",
        admin_password_hash=admin_hash,
        default_client_secret=default_client_secret,
        member_client_secret=member_client_secret,
        origin="http://localhost:48080",
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE system_users SET must_change_password=0 WHERE id=10100000010001 AND deleted=0"
        )
        assert cursor.rowcount == 1
    return {
        "admin_username": "admin",
        "admin_password": admin_password,
        "default_client_id": "default",
        "default_client_secret": default_client_secret,
        "member_client_id": "member",
        "member_client_secret": member_client_secret,
    }


@pytest.fixture(scope="module")
def member_database():
    """在提供本轮 MySQL/Redis 资源清单时准备独立测试库，缺省时按原条件跳过。"""
    root = Path(__file__).resolve().parents[2]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL/Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")
    sql_files = [
        *sorted((root / "dushan-backend/sql/mysql/system").glob("*.sql")),
        *sorted((root / "dushan-backend/sql/mysql/infra").glob("*.sql")),
        *sorted((root / "dushan-backend/sql/mysql/member").glob("*.sql")),
    ]
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="member_",
        purpose="module_member",
        repo_root=root,
        sql_files=sql_files,
        include_redis_db=0,
    ) as handle:
        handle.credentials = _initialize_member_test_credentials(root, handle[2])
        yield handle


@pytest.fixture(scope="module")
def member_test_credentials(member_database):
    return member_database.credentials


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def member_app(member_database, tmp_path_factory):
    """按部署裁定启用 framework、system、infra、member 四个模块并装配真实 ASGI 应用。"""
    from server.starter_server import StarterServer

    resources, name, _ = member_database
    values = ConfigFactory.values()
    folder = tmp_path_factory.mktemp("member-config")
    values["modules"]["enabled"] = ["framework", "system", "infra", "member"]
    values["server"]["reload"] = False
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    models = values["config"]["models"]
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=914,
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
    models["protection"].update(enabled=True)
    models["system"].update(
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
        refresh_cookie_secure=False,
        allowed_origins=["http://testserver"],
    )
    models["member_auth"].update(refresh_cookie_secure=False)
    (folder / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    app = StarterServer.create_app(base_dir=folder, app_env="dev", environ={})
    app.state.test_credentials = member_database.credentials
    app.add_middleware(HttpRouteCoverage)
    bind_application_database(app, owned_mysql_checkout(resources, name))
    async with app.router.lifespan_context(app):
        app.state.startup_loop = asyncio.get_running_loop()
        HttpRouteCoverage.register(app)
        yield app

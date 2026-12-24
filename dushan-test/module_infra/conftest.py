import hashlib
import json
import os
import secrets
import shutil
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import bcrypt
import pytest
import pytest_asyncio
import yaml
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import bind_application_database, owned_mysql_checkout
from fixtures.http_route_coverage import HttpRouteCoverage
from fixtures.resource_ownership import bind_application_redis_flush, owned_mysql_database
from framework.starter_i18n.config.i18n_locale_root import I18nLocaleRoot
from framework.starter_i18n.config.i18n_options import I18nOptions
from framework.starter_i18n.core.accept_language_parser import AcceptLanguageParser
from framework.starter_i18n.core.i18n_loader import I18nLoader
from framework.starter_i18n.public import I18nTranslator


@pytest.fixture(scope="module")
def infra_translator() -> I18nTranslator:
    options = ConfigFactory.build(I18nOptions, "i18n")
    root = Path(__file__).resolve().parents[2] / "dushan-backend/module_infra/definitions/i18n"
    catalog = I18nLoader(
        options=options,
        locale_roots=(I18nLocaleRoot(path=root, scope="infra", required=True),),
    ).load()
    return I18nTranslator(catalog, AcceptLanguageParser(options))


def _initialize_infra_test_credentials(connection) -> dict[str, str]:
    """在基础设施模块独立测试库显式初始化随机管理员口令、default 客户端密钥与文件域名。"""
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
        cursor.execute(
            "UPDATE infra_file_config SET config=%s "
            "WHERE id=10300000040001 AND storage=1 AND deleted=0",
            (json.dumps({"domain": "http://localhost:48080"}, separators=(",", ":")),),
        )
    return {
        "admin_username": "admin",
        "admin_password": admin_password,
        "default_client_id": "default",
        "default_client_secret": default_client_secret,
    }


@pytest.fixture(scope="module")
def infra_database():
    root = Path(__file__).resolve().parents[2]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL/Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")
    sql_files = [
        *sorted((root / "dushan-backend/sql/mysql/system").glob("*.sql")),
        *sorted((root / "dushan-backend/sql/mysql/infra").glob("*.sql")),
    ]
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="infra_",
        purpose="module_infra",
        repo_root=root,
        sql_files=sql_files,
        include_redis_db=0,
    ) as handle:
        handle.credentials = _initialize_infra_test_credentials(handle[2])
        yield handle


@pytest.fixture(scope="module")
def infra_test_credentials(infra_database):
    return infra_database.credentials


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def infra_app(infra_database, tmp_path_factory):
    from server.starter_server import StarterServer

    resources, name, _ = infra_database
    values = ConfigFactory.values()
    folder = tmp_path_factory.mktemp("infra-config")
    values["modules"]["enabled"] = ["framework", "system", "infra"]
    values["server"]["reload"] = False
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    models = values["config"]["models"]
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        dynamic_enabled=True,
        id_strategy="snowflake",
        snowflake_machine_id=923,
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
        user_register_enabled=True,
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        refresh_cookie_secure=False,
        allowed_origins=["http://testserver"],
    )
    models["job"].update(
        enabled=True, owner_enabled=True, poll_seconds=0.05, reconciliation_seconds=0.2
    )
    models["mq"].update(enabled=True, signing_secret=uuid4().hex + uuid4().hex)
    models["websocket"].update(
        enabled=True,
        signing_secret=uuid4().hex + uuid4().hex,
        allowed_origins=["http://testserver"],
    )
    mysqldump = shutil.which("mysqldump", path=resources["mysql_bin"])
    assert mysqldump is not None, (
        f"未在资源清单 mysql_bin ({resources['mysql_bin']}) 中找到 mysqldump"
    )
    models["infra_backup"].update(
        enabled=True,
        executable=mysqldump,
        output_directory=str(folder / "Temp/backups"),
    )
    values["config"]["reload_enabled"] = True
    values["page"]["fetch_all_enabled"] = True
    (folder / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    app = StarterServer.create_app(base_dir=folder, app_env="dev", environ={})
    bind_application_database(app, owned_mysql_checkout(resources, name))
    app.state.test_credentials = infra_database.credentials
    app.add_middleware(HttpRouteCoverage)
    async with app.router.lifespan_context(app):
        with bind_application_redis_flush(app, infra_database.lease):
            HttpRouteCoverage.register(app)
            yield app


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def admin_client(infra_app):
    async with AsyncClient(
        transport=ASGITransport(app=infra_app), base_url="http://testserver"
    ) as client:
        response = (
            await client.post(
                "/admin-api/system/auth/login",
                json={
                    "username": infra_app.state.test_credentials["admin_username"],
                    "password": infra_app.state.test_credentials["admin_password"],
                },
            )
        ).json()
        assert response["code"] == 0, response
        client.headers["Authorization"] = "Bearer " + response["data"]["accessToken"]
        yield client


@pytest.fixture
def mysql_pool_stub():
    """用内存库实际借还连接，仅替换 MySQL 实例、运行及库标记的查询结果。"""

    def create():
        engine = create_async_engine("sqlite+aiosqlite://")
        pool = SimpleNamespace(
            engine=engine,
            instance="local",
            database="owned",
            run="run_test",
            stamp=hashlib.sha256(b"run_test:owned").hexdigest(),
            operations=[],
            disposed=0,
        )

        @event.listens_for(engine.sync_engine, "before_cursor_execute", retval=True)
        def respond(conn, cursor, statement, params, context, many):
            if statement == "SELECT @@server_uuid, DATABASE()":
                pool.operations.append("instance")
                return "SELECT ?, ?", (pool.instance, pool.database)
            if "mysql.dushan_test_run" in statement:
                pool.operations.append("run")
                if pool.run is None:
                    return "SELECT 1, 1 WHERE 0", ()
                return "SELECT ?, ?", (pool.run, pool.instance)
            if "dushan_test_owner" in statement:
                pool.operations.append("owner")
                return "SELECT ?", (pool.stamp,)
            if statement.lstrip().startswith(("CREATE TABLE", "INSERT", "DELETE")):
                pool.operations.append(statement.split()[0])
            return statement, params

        @event.listens_for(engine.sync_engine, "engine_disposed")
        def disposed(engine):
            pool.disposed += 1

        return pool

    return create

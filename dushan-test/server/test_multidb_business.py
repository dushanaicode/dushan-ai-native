import json
import logging
import os
import re
import secrets
from contextlib import asynccontextmanager, redirect_stderr, redirect_stdout
from datetime import datetime
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import asyncpg
import bcrypt
import pymysql
import pytest
import pytest_asyncio
import yaml
from httpx import ASGITransport, AsyncClient
from openpyxl import load_workbook
from pymysql.constants import CLIENT
from sqlalchemy import delete, event, func, insert, inspect, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from fixtures.release_sql import (
    DEFAULT_MODULES,
    RELEASE_SQL_FILES,
    TABLE_COUNTS,
    resolve_release_sql_files,
)
from fixtures.resource_ownership import (
    ExclusiveResourceLock,
    build_isolated_database_name,
    database_marker_sql,
    load_multidb_targets,
    owned_redis_database,
    quote_database_identifier,
    verify_database_checkout,
    verify_live_database,
)
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_mq.model.outbox_job_parameters import OutboxJobParameters
from module_infra.dal.dataobject.job.job_do import JobDO
from module_system.dal.dataobject.dept.post_do import PostDO
from module_system.dal.dataobject.social.social_client_do import SocialClientDO
from server.starter_server import StarterServer


def _load_business_targets(
    targets_path: str | None,
    *,
    repo_root: Path | None = None,
) -> list[dict]:
    if targets_path is None:
        return [{"name": "unconfigured", "url": ""}]
    return load_multidb_targets(targets_path, repo_root=repo_root)


TARGETS_PATH = (
    os.environ["DUSHAN_BUSINESS_DATABASE_TARGETS"]
    if "DUSHAN_BUSINESS_DATABASE_TARGETS" in os.environ
    else None
)
TARGETS = _load_business_targets(TARGETS_PATH)
SHARED_TARGETS = [row for row in TARGETS if row["name"] != "dm"]
DM_TARGETS = [row for row in TARGETS if row["name"] == "dm"]
assert len(SHARED_TARGETS) + len(DM_TARGETS) == len(TARGETS) and len(TARGETS) > 0


async def _execute_setup(operation, diagnostic: str):
    """驱动可将语句字面量写入异常和日志。只在执行该语句时隔离输出。"""
    with (
        redirect_stdout(StringIO()),
        redirect_stderr(StringIO()),
        patch.object(logging.getLogger("sqlalchemy.engine.Engine"), "disabled", True),
    ):
        try:
            return await operation
        except (SQLAlchemyError, pymysql.MySQLError, asyncpg.PostgresError, asyncpg.InterfaceError):
            failure = AssertionError(diagnostic)
    raise failure


@pytest.mark.asyncio(loop_scope="class")
class TestMultidbBusiness:
    __test__ = bool(SHARED_TARGETS)
    MYSQL_DATABASES = {"mysql", "tidb", "oceanbase"}
    _CREDENTIALS_BY_URL: dict[str, dict[str, str]] = {}

    @pytest_asyncio.fixture(
        scope="class",
        loop_scope="class",
        params=SHARED_TARGETS,
        ids=[row["name"] for row in SHARED_TARGETS],
    )
    @classmethod
    async def business_database(cls, request, tmp_path_factory):
        async with cls._business_database(request, tmp_path_factory) as database:
            yield database

    @classmethod
    @asynccontextmanager
    async def _business_database(cls, request, tmp_path_factory):
        """为每个显式提供的实例创建独立空库，装载发布 SQL 后在退出时删除。"""
        __tracebackhide__ = True
        if TARGETS_PATH is None:
            pytest.skip("需要数据库实例清单 DUSHAN_BUSINESS_DATABASE_TARGETS")
        root = Path(__file__).resolve().parents[2]
        target = request.param
        dialect = target["name"]
        name = build_isolated_database_name("multidb_", dialect=dialect)
        quoted = quote_database_identifier(name, dialect=dialect)
        url = make_url(target["url"])
        mysql = dialect in cls.MYSQL_DATABASES
        dm = dialect == "dm"
        dm_connect_args = {"connection_timeout": 10} if dm else {}
        options = {"client_flag": CLIENT.MULTI_STATEMENTS} if mysql else dict(dm_connect_args)
        admin_url = (
            url
            if dm
            else url.set(
                database="mysql" if mysql else "test" if dialect == "kingbase" else "postgres"
            )
        )
        admin_database = admin_url.username if dm else admin_url.database
        target_lock = ExclusiveResourceLock(
            Path(target["lock_dir"]) / f"multidb-{dialect}.lock",
            resource_root=Path(target["resource_root"]),
            run_id=target["run_id"],
            purpose=f"multidb_business:{dialect}",
        )
        admin = None
        created = False
        engine = None
        loaded = []
        evidence_path = tmp_path_factory.mktemp("business-load") / f"{dialect}.json"
        evidence = {
            "database": dialect,
            "schema": name,
            "test": request.node.nodeid,
            "version": None,
            "loaded": loaded,
            "dropped": False,
        }
        evidence_path.write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        target_lock.acquire()
        try:
            admin = create_async_engine(
                admin_url,
                isolation_level="AUTOCOMMIT",
                connect_args=dm_connect_args,
                hide_parameters=True,
            )
            async with admin.connect() as connection:
                target_lock.assert_held()
                await connection.run_sync(verify_live_database, target, database=admin_database)
                if dm:
                    password = "Business@" + uuid4().hex
                    await _execute_setup(
                        connection.exec_driver_sql(
                            f'CREATE USER {quoted} IDENTIFIED BY "{password}"'
                        ),
                        "dm step=create-user code=DRIVER_ERROR",
                    )
                    test_url = url.set(username=name, password=password, database="")
                else:
                    suffix = " CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci" if mysql else ""
                    if dialect == "opengauss":
                        suffix = " DBCOMPATIBILITY 'PG'"
                    await _execute_setup(
                        connection.exec_driver_sql(f"CREATE DATABASE {quoted}{suffix}"),
                        f"{dialect} step=create-database code=DRIVER_ERROR",
                    )
                    test_url = url.set(database=name)
                await _execute_setup(
                    connection.exec_driver_sql(
                        database_marker_sql(name, dialect, target["run_id"])
                    ),
                    f"{dialect} step=mark code=DRIVER_ERROR",
                )
                created = True
                if dm:
                    await _execute_setup(
                        connection.exec_driver_sql(f"GRANT RESOURCE TO {quoted}"),
                        "dm step=grant code=DRIVER_ERROR",
                    )
            engine = create_async_engine(
                test_url,
                isolation_level="AUTOCOMMIT",
                connect_args=options,
                hide_parameters=True,
            )
            sql_root = root / "dushan-backend/sql" / dialect
            paths = resolve_release_sql_files(sql_root)
            assert len(paths) == 30, sql_root
            async with engine.connect() as connection:
                target_lock.assert_held()
                await connection.run_sync(
                    verify_live_database, target, database=name, owned_name=name
                )
                version_error = f"{dialect} step=version code=DRIVER_ERROR"
                if dm:
                    evidence["version"] = (
                        await _execute_setup(
                            connection.exec_driver_sql("SELECT BANNER FROM V$VERSION"),
                            version_error,
                        )
                    ).scalar()
                else:
                    evidence["version"] = await _execute_setup(
                        connection.scalar(select(func.version())), version_error
                    )
                raw = await connection.get_raw_connection()
                driver = raw.driver_connection
                load_error = f"{dialect} step=load code=DRIVER_ERROR"
                for path in paths:
                    sql = path.read_text(encoding="utf-8")
                    if mysql:
                        async with driver.cursor() as cursor:
                            await _execute_setup(cursor.execute(sql), load_error)
                            while await _execute_setup(cursor.nextset(), load_error):
                                pass
                    elif dm:
                        for statement in cls._dm_statements(sql):
                            await _execute_setup(connection.exec_driver_sql(statement), load_error)
                    else:
                        await _execute_setup(driver.execute(sql), load_error)
                    loaded.append(path.relative_to(root).as_posix())
                false_lit = "FALSE" if not mysql and not dm else "0"
                admin_password = "Aa9!" + secrets.token_urlsafe(9)
                demo_password = "Bb8@" + secrets.token_urlsafe(9)
                default_secret = "Aa9!" + secrets.token_hex(30)
                member_secret = "Cc7#" + secrets.token_hex(30)
                admin_hash = bcrypt.hashpw(
                    admin_password.encode(), bcrypt.gensalt(rounds=12)
                ).decode()
                demo_hash = bcrypt.hashpw(
                    demo_password.encode(), bcrypt.gensalt(rounds=12)
                ).decode()
                user_update = text(
                    "UPDATE system_users SET password=:value, "
                    f"must_change_password={false_lit}, status=1 "
                    "WHERE id=:identifier AND status=0 "
                    f"AND password='!UNINITIALIZED!' AND deleted={false_lit}"
                )
                client_update = text(
                    "UPDATE system_oauth2_client SET secret=:value, status=1 "
                    "WHERE client_id=:identifier AND status=0 "
                    f"AND secret='!UNINITIALIZED!' AND deleted={false_lit}"
                )
                for step, (stmt, identifier, value) in enumerate(
                    (
                        (user_update, 10100000010001, admin_hash),
                        (user_update, 10100000010004, demo_hash),
                        (client_update, "default", default_secret),
                        (client_update, "member", member_secret),
                    ),
                    start=1,
                ):
                    result = await _execute_setup(
                        connection.execute(stmt, {"identifier": identifier, "value": value}),
                        f"{dialect} step={step} rowcount=unknown",
                    )
                    if result.rowcount != 1:
                        raise AssertionError(f"{dialect} step={step} rowcount={result.rowcount}")
                await _execute_setup(
                    connection.exec_driver_sql(
                        'UPDATE infra_file_config SET config=\'{"domain":"http://testserver"}\' '
                        f"WHERE id=10300000040001 AND storage=1 AND deleted={false_lit}"
                    ),
                    f"{dialect} step=config code=DRIVER_ERROR",
                )

            def verify_business_checkout(connection):
                if connection.engine.url == test_url:
                    verify_database_checkout(connection, target, database=name, owned_name=name)

            rendered_url = test_url.render_as_string(hide_password=False)
            event.listen(Engine, "engine_connect", verify_business_checkout)
            TestMultidbBusiness._CREDENTIALS_BY_URL[rendered_url] = {
                "admin_password": admin_password,
                "demo_password": demo_password,
                "default_client_secret": default_secret,
                "member_client_secret": member_secret,
            }
            try:
                yield dialect, rendered_url, engine, loaded
            finally:
                TestMultidbBusiness._CREDENTIALS_BY_URL.pop(rendered_url, None)
                event.remove(Engine, "engine_connect", verify_business_checkout)
        finally:
            try:
                try:
                    if engine is not None:
                        await engine.dispose()
                finally:
                    if admin is not None:
                        try:
                            if created:
                                target_lock.assert_held()
                                async with admin.connect() as connection:
                                    await connection.run_sync(
                                        verify_live_database,
                                        target,
                                        database=admin_database,
                                        owned_name=name,
                                    )
                                    await _execute_setup(
                                        connection.exec_driver_sql(
                                            f"DROP USER {quoted} CASCADE"
                                            if dm
                                            else f"DROP DATABASE {quoted}"
                                        ),
                                        f"{dialect} step=drop code=DRIVER_ERROR",
                                    )
                                evidence["dropped"] = True
                        finally:
                            await admin.dispose()
            finally:
                target_lock.release()
                evidence_path.write_text(
                    json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
                )

    @pytest_asyncio.fixture(scope="class", loop_scope="class")
    @classmethod
    async def business_app(cls, business_database, tmp_path_factory):
        async with cls._business_app(business_database, tmp_path_factory) as app:
            yield app

    @classmethod
    @asynccontextmanager
    async def _business_app(cls, business_database, tmp_path_factory):
        """按默认清单启动业务模块，Redis 使用经归属校验并独占锁定的第 13 个逻辑库。"""
        if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
            pytest.skip("需要 Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")
        root = Path(__file__).resolve().parents[2]
        _, url, _, _ = business_database
        with owned_redis_database(
            resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
            db=13,
            purpose="multidb_business_redis",
            repo_root=root,
        ) as (resources, _, _):
            folder = tmp_path_factory.mktemp("multidb-business")
            values = ConfigFactory.values()
            values["modules"]["enabled"] = list(DEFAULT_MODULES)
            values["server"]["reload"] = False
            values["banner"]["enabled"] = False
            values["log"].update(enable_file_overall=False, console_level="WARNING")
            values["page"]["fetch_all_enabled"] = True
            models = values["config"]["models"]
            models["pay"] = json.loads(
                (root / "dushan-test/module_pay/contracts/local-config.json").read_text("utf-8")
            )
            models["pay"].update(mock_enabled=False, credentials=[])
            models["im"] = dict(ws_mode="direct", gateway_token=None, signing_secret=None)
            models["websocket"].update(
                enabled=True, transport="local", allowed_origins=["http://testserver"]
            )
            models["database"].update(
                enabled=True,
                health_check_enabled=False,
                dynamic_enabled=True,
                id_strategy="snowflake",
                snowflake_machine_id=936,
                sources=[
                    dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
                ],
            )
            models["cache"].update(
                enabled=True,
                host="127.0.0.1",
                port=resources["redis_port"],
                clients=[dict(name="default", db=13)],
            )
            models["security"].update(enabled=True, permission_cache_enabled=True)
            models["data_permission"].update(enabled=True, cache_enabled=True)
            models["protection"]["enabled"] = True
            models["qr_login"]["enabled"] = False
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
            async with app.router.lifespan_context(app):
                yield app

    @classmethod
    def _credentials_for_app(cls, business_app) -> dict[str, str]:
        """按应用绑定的主数据源 URL 精确查表获取当轮测试凭据，兼容独立装配的多库调用方。"""
        __tracebackhide__ = True
        db_settings = business_app.state.bootstrap.definitions.configuration.get_config(
            DatabaseSettings
        )
        primaries = [source for source in db_settings.sources if source.role == "primary"]
        if len(primaries) != 1:
            raise AssertionError("step=login code=PRIMARY_COUNT")
        key = primaries[0].url.get_secret_value()
        if key not in TestMultidbBusiness._CREDENTIALS_BY_URL:
            raise AssertionError("step=login code=CREDENTIALS_MISSING")
        return TestMultidbBusiness._CREDENTIALS_BY_URL[key]

    @pytest_asyncio.fixture(scope="class", loop_scope="class")
    @classmethod
    async def business_client(cls, business_app):
        async with cls._business_client(business_app) as client:
            yield client

    @classmethod
    @asynccontextmanager
    async def _business_client(cls, business_app):
        """用本轮显式初始化的管理员凭据登录并保留服务端签发的令牌。"""
        __tracebackhide__ = True
        credentials = cls._credentials_for_app(business_app)
        async with AsyncClient(
            transport=ASGITransport(app=business_app), base_url="http://testserver"
        ) as client:
            result = cls._data(
                await client.post(
                    "/admin-api/system/auth/login",
                    json={
                        "username": "admin",
                        "password": credentials["admin_password"],
                    },
                )
            )
            client.headers["Authorization"] = "Bearer " + result["accessToken"]
            yield client

    @staticmethod
    def _dm_statements(source):
        """分割发布 SQL 的语句，保留字符串和注释内的分号。"""
        start = 0
        for token in re.finditer(
            r"'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"|--[^\n]*|/\*.*?\*/|;", source, re.DOTALL
        ):
            if token.group() == ";":
                yield source[start : token.start()]
                start = token.end()
        if source[start:].strip():
            raise AssertionError("dm step=load code=UNTERMINATED_SQL")

    @staticmethod
    def _data(response):
        """校验真实 HTTP 与业务响应后返回数据。"""
        __tracebackhide__ = True
        if response.status_code != 200:
            raise AssertionError("step=http code=UNEXPECTED_STATUS")
        payload = response.json()
        if payload["code"] != 0:
            raise AssertionError("step=http code=BUSINESS_ERROR")
        return payload["data"]

    @classmethod
    async def _create(cls, client, resource, payload):
        """通过业务创建接口写入并取得主键。"""
        return cls._data(await client.post(f"/admin-api/system/{resource}/create", json=payload))

    async def test_load_all_sql(self, business_database):
        """确认全部 30 份发布 SQL 均已按序执行，并核对 109 表及会员种子。"""
        name, _, engine, loaded = business_database
        assert loaded == [f"dushan-backend/sql/{name}/{rel}" for rel in RELEASE_SQL_FILES]
        async with engine.connect() as connection:
            tables = await connection.run_sync(lambda sync: inspect(sync).get_table_names())
            if name == "dm":
                for table in ("system_users", "infra_config_type", "member_config"):
                    result = await connection.exec_driver_sql(
                        f"SELECT IDENT_CURRENT('{table.upper()}') + IDENT_INCR('{table.upper()}'), "
                        f"(SELECT max(id) FROM {table})"
                    )
                    next_id, maximum_id = result.one()
                    assert next_id > maximum_id, table
            elif name not in self.MYSQL_DATABASES:
                for table in ("system_users", "infra_config_type", "member_config"):
                    result = await connection.exec_driver_sql(
                        f"SELECT nextval(pg_get_serial_sequence('{table}', 'id')) > "
                        f"(SELECT max(id) FROM {table})"
                    )
                    assert result.scalar_one() is True, table
            false_lit = "FALSE" if name not in self.MYSQL_DATABASES and name != "dm" else "0"
            member_cfg_count = (
                await connection.exec_driver_sql(
                    f"SELECT COUNT(*) FROM member_config WHERE deleted={false_lit}"
                )
            ).scalar_one()
            assert member_cfg_count == 1
            config = await connection.exec_driver_sql(
                "SELECT id, assignment_mode, max_concurrent_per_agent, version, dispatch_no "
                f"FROM im_config WHERE deleted={false_lit}"
            )
            assert config.one() == (10500000020001, "claim", 3, 1, 0)
        table_set = {t.lower() for t in tables}
        assert {
            "system_users",
            "system_post",
            "infra_config_data",
            "infra_job",
            "member_user",
            "member_config",
            "member_address",
            "crm_customer",
            "crm_contact",
            "crm_follow_up",
            "crm_receivable",
            "crm_bpm_rule",
            "crm_bpm_instance",
            "crm_bpm_task",
            "crm_bpm_cc",
            "im_config",
            "im_conversation",
            "im_service_session",
            "im_service_event",
            "im_reception",
            "im_agent_state",
            "im_participant",
            "im_message",
        } <= table_set
        if name in self.MYSQL_DATABASES or name == "dm":
            table_set.remove("dushan_test_owner")
        assert len(table_set) == 109
        for module, count in TABLE_COUNTS.items():
            assert sum(t.startswith(f"{module}_") for t in table_set) == count

    async def test_outbox_dispatch_job_seed(self, business_database):
        """补扫任务使用处理器默认参数，等待开启 MQ 后启用。"""
        _, _, engine, _ = business_database
        async with engine.connect() as connection:
            result = await connection.execute(
                select(JobDO.__table__).where(JobDO.handler_name == "mq.outbox.dispatch")
            )
            row = result.mappings().one()
        assert row["status"] == 2
        assert "开启 MQ 后启用" in row["name"]
        assert row["deleted"] is False
        assert row["cron_expression"] == "* * * * *"
        assert row["parameters"] == OutboxJobParameters().model_dump()
        assert json.loads(row["handler_param"]) == row["parameters"]
        assert row["max_instances"] == 1
        assert row["monitor_timeout"] is None
        assert row["timeout_seconds"] == 300
        assert row["retry_count"] == 3
        assert row["retry_interval"] == 5000
        assert row["retry_backoff"] == 1
        assert row["stop_after_failure"] is False
        assert row["revision"]
        assert row["effective_at"] is not None

    async def test_json_default(self, business_database):
        """省略认证配置执行真实模型插入，确认默认值保存为空 JSON 对象。"""
        _, _, engine, _ = business_database
        identifier = uuid4().int >> 65
        now = datetime(2026, 10, 5)
        async with engine.begin() as connection:
            await connection.execute(
                insert(SocialClientDO).values(
                    id=identifier,
                    name="JSON默认值验证",
                    social_type=31,
                    user_type=2,
                    client_id=uuid4().hex,
                    client_secret="test-only",
                    creator="system",
                    updater="system",
                    create_time=now,
                    update_time=now,
                    deleted=False,
                    status=1,
                )
            )
            actual = await connection.scalar(
                select(SocialClientDO.auth_config).where(SocialClientDO.id == identifier)
            )
            assert actual == {}
            await connection.execute(delete(SocialClientDO).where(SocialClientDO.id == identifier))

    async def test_admin_login(self, business_client):
        """管理员令牌可以取得本人及权限信息。"""
        data = self._data(await business_client.get("/admin-api/system/auth/get-permission-info"))
        assert data["user"]["username"] == "admin"

    @pytest.mark.parametrize(
        "channels, expected_indices",
        [
            (["INTERNAL"], [0, 2]),
            (["SMS"], []),
            (["INTERNAL", "MAIL"], [0, 1, 2]),
        ],
        ids=["matching", "missing", "or"],
    )
    async def test_notice_channel_json_filter(self, business_client, channels, expected_indices):
        """通知模板按渠道精确筛选，多渠道取并集且同一模板不重复计数。"""
        title = "channels" + uuid4().hex[:12]
        identifiers = []
        for saved_channels in (["INTERNAL"], ["MAIL"], ["INTERNAL", "MAIL"]):
            identifiers.append(
                await self._create(
                    business_client,
                    "notification",
                    {
                        "title": title,
                        "content": "渠道筛选验证",
                        "type": 2,
                        "userType": 2,
                        "channels": saved_channels,
                        "status": 1,
                        "publisher": "渠道筛选测试",
                    },
                )
            )
        data = self._data(
            await business_client.get(
                "/admin-api/system/notification/page",
                params={"title": title, "channels": channels},
            )
        )
        assert {row["id"] for row in data["items"]} == {
            identifiers[index] for index in expected_indices
        }
        assert data["total"] == len(expected_indices)
        for identifier in identifiers:
            self._data(
                await business_client.delete(
                    "/admin-api/system/notification/delete", params={"id": identifier}
                )
            )

    async def test_demo_login_and_write_rejected(self, business_app):
        """演示用户可以登录及查询，写请求被只读保护拒绝。"""
        __tracebackhide__ = True
        credentials = self._credentials_for_app(business_app)
        async with AsyncClient(
            transport=ASGITransport(app=business_app), base_url="http://testserver"
        ) as client:
            data = self._data(
                await client.post(
                    "/admin-api/system/auth/login",
                    json={
                        "username": "demo",
                        "password": credentials["demo_password"],
                    },
                )
            )
            client.headers["Authorization"] = "Bearer " + data["accessToken"]
            info = self._data(await client.get("/admin-api/system/auth/get-permission-info"))
            assert info["user"]["username"] == "demo"
            self._data(await client.get("/admin-api/system/user/page"))
            denied = await client.post(
                "/admin-api/system/dept/create",
                json={"name": "denied", "parentId": "0", "sort": 1, "status": 1},
            )
            if denied.json()["code"] != 901:
                raise AssertionError("step=demo-write code=EXPECTED_DENIAL")

    @pytest.mark.parametrize(
        "path",
        [
            "system/user/page",
            "system/dept/list",
            "system/dept/post/page",
            "system/permission/role/page",
            "system/permission/menu/list",
            "system/dict/type/page",
            "system/dict/data/page",
            "system/logger/login-log/page",
            "system/logger/operate-log/page",
            "system/mail/account/page",
            "system/mail/template/page",
            "system/mail/log/page",
            "system/sms/channel/page",
            "system/sms/template/page",
            "system/sms/log/page",
            "system/social/client/page",
            "system/social/user/page",
            "system/oauth2/client/page",
            "system/oauth2/token/page",
            "system/notification/page",
            "system/announcement/page",
            "infra/config/page",
            "infra/config/type/page",
            "infra/file/config/page",
            "infra/file/page",
            "infra/data-source/page",
            "infra/job/page",
            "infra/job/log/page",
            "infra/mq/page",
            "infra/mq/log/page",
            "infra/logger/api-access-log/page",
            "infra/logger/api-error-log/page",
            "infra/codegen/table/page",
            "member/user/page",
            "member/group/page",
            "member/tag/page",
            "member/level/list",
            "member/level-record/page",
            "member/experience-record/page",
            "member/point/record/page",
            "member/sign-in/config/list",
            "member/sign-in/record/page",
            "member/profile-index/page",
            "member/segment/page",
        ],
    )
    async def test_list_and_page(self, business_client, path):
        """逐项执行 System、Infra 与 Member 主要列表和分页接口。"""
        data = self._data(await business_client.get("/admin-api/" + path))
        if path.endswith("/page"):
            assert isinstance(data["items"], list)
            assert data["total"] >= len(data["items"])
        else:
            assert isinstance(data, list)

    async def test_member_config_and_public_endpoints(self, business_client, business_app):
        """核对会员种子配置回读及 App 公开查询在多方言真库下正常返回。"""
        config = self._data(await business_client.get("/admin-api/member/config/get"))
        assert config is not None
        async with AsyncClient(
            transport=ASGITransport(app=business_app), base_url="http://testserver"
        ) as public_client:
            levels = self._data(await public_client.get("/app-api/member/level/list"))
            sign_ins = self._data(await public_client.get("/app-api/member/sign-in/config/list"))
            assert isinstance(levels, list)
            assert isinstance(sign_ins, list)

    @pytest.mark.parametrize("resource", ["dept", "dept/post", "dict/type", "dict/data"])
    async def test_create_update_delete(self, business_client, resource):
        """部门、岗位、字典类型及字典数据完成创建、修改和逻辑删除。"""
        key = "crud_" + uuid4().hex[:12]
        payload = {"name": key, "status": 1}
        parent = None
        match resource:
            case "dept":
                payload.update(parentId="0", sort=1)
            case "dept/post":
                payload.update(code=key, sort=1)
            case "dict/type":
                payload.update(type=key)
            case "dict/data":
                parent = await self._create(
                    business_client, "dict/type", {"name": key, "type": key, "status": 1}
                )
                payload = {"label": key, "value": key, "dictType": key, "sort": 1, "status": 1}
        path = f"/admin-api/system/{resource}"
        identifier = await self._create(business_client, resource, payload)
        field = "label" if resource == "dict/data" else "name"
        payload.update(id=identifier)
        payload[field] = key + "改"
        self._data(await business_client.put(path + "/update", json=payload))
        data = self._data(await business_client.get(path + "/get", params={"id": identifier}))
        assert data[field] == key + "改"
        self._data(await business_client.delete(path + "/delete", params={"id": identifier}))
        endpoint = "/list" if resource == "dept" else "/page"
        data = self._data(
            await business_client.get(path + endpoint, params={field: payload[field]})
        )
        rows = data if resource == "dept" else data["items"]
        assert identifier not in {row["id"] for row in rows}
        if parent is not None:
            self._data(
                await business_client.delete(
                    "/admin-api/system/dict/type/delete", params={"id": parent}
                )
            )

    @pytest.mark.parametrize("symbol", ["%", "_", "\\"])
    @pytest.mark.parametrize("resource", ["dept", "dept/post", "dict/type"])
    async def test_like_special_characters(self, business_client, resource, symbol):
        """模糊查询中的百分号、下划线及反斜线按字面量匹配。"""
        key = "like_" + uuid4().hex[:8]
        identifiers = []
        for suffix in (symbol, "X"):
            payload = {"name": key + suffix + "尾", "status": 1}
            if resource == "dept":
                payload.update(parentId="0", sort=1)
            elif resource == "dept/post":
                payload.update(code=uuid4().hex, sort=1)
            else:
                payload.update(type=uuid4().hex)
            identifiers.append(await self._create(business_client, resource, payload))
        path = f"/admin-api/system/{resource}"
        endpoint = "/list" if resource == "dept" else "/page"
        data = self._data(await business_client.get(path + endpoint, params={"name": key + symbol}))
        rows = data if resource == "dept" else data["items"]
        assert [row["id"] for row in rows] == identifiers[:1]
        for identifier in identifiers:
            self._data(await business_client.delete(path + "/delete", params={"id": identifier}))

    @pytest.mark.parametrize("path", ["system/dept/post", "system/dict/type", "infra/config"])
    async def test_export_excel(self, business_client, path):
        """读取实际导出的 XLSX 工作簿，验证查询、序列化与响应输出。"""
        response = await business_client.get(f"/admin-api/{path}/export-excel")
        if response.status_code != 200:
            raise AssertionError("step=export code=UNEXPECTED_STATUS")
        assert "spreadsheetml" in response.headers["content-type"]
        workbook = load_workbook(BytesIO(response.content), read_only=True)
        try:
            assert workbook.active.max_row >= 1
            assert next(workbook.active.values)
        finally:
            workbook.close()

    async def test_soft_delete_reuses_unique_code(self, business_client, business_database):
        """连续删除及复用岗位编码，核对唯一约束忽略全部已删除记录。"""
        _, _, engine, _ = business_database
        code = "reuse_" + uuid4().hex
        payload = {"name": code, "code": code, "sort": 1, "status": 1}
        identifiers = []
        for _ in range(3):
            identifier = await self._create(business_client, "dept/post", payload)
            identifiers.append(int(identifier))
            self._data(
                await business_client.delete(
                    "/admin-api/system/dept/post/delete", params={"id": identifier}
                )
            )
        async with engine.connect() as connection:
            deleted = await connection.scalar(
                select(func.count())
                .select_from(PostDO)
                .where(PostDO.id.in_(identifiers), PostDO.deleted.is_(True))
            )
        assert deleted == 3


class TestDmBusiness(TestMultidbBusiness):
    __test__ = bool(DM_TARGETS)

    @pytest_asyncio.fixture(
        loop_scope="class", params=DM_TARGETS, ids=[row["name"] for row in DM_TARGETS]
    )
    @classmethod
    async def business_database(cls, request, tmp_path_factory):
        """达梦每个测试使用独立用户及同名模式，退出时连同数据一起删除。"""
        async with cls._business_database(request, tmp_path_factory) as database:
            yield database

    @pytest_asyncio.fixture(loop_scope="class")
    @classmethod
    async def business_app(cls, business_database, tmp_path_factory):
        async with cls._business_app(business_database, tmp_path_factory) as app:
            yield app

    @pytest_asyncio.fixture(loop_scope="class")
    @classmethod
    async def business_client(cls, business_app):
        async with cls._business_client(business_app) as client:
            yield client


def _publish_manifest(path: Path, data: dict | list) -> None:
    staged = path.with_suffix(".tmp")
    staged.write_text(json.dumps(data), encoding="utf-8")
    staged.replace(path)


def _single_resource_manifest(tmp_path: Path) -> tuple[Path, dict]:
    res_root = tmp_path / "Temp" / "sys-res"
    redis_dir = res_root / "redis"
    mysql_data = res_root / "mysql/data"
    lock_dir = res_root / "locks"
    for folder in (redis_dir, mysql_data, lock_dir):
        folder.mkdir(parents=True)
    manifest_path = res_root / "resources.json"
    instance_id = str(uuid4())
    manifest_data = {
        "tool": "single",
        "schema_version": 2,
        "run_id": uuid4().hex,
        "instance_id": instance_id,
        "resource_root": str(res_root),
        "lock_dir": str(lock_dir),
        "mysql_bin": str(tmp_path),
        "mysql_datadir": str(mysql_data),
        "mysql_pid_file": str(res_root / "mysql/mysqld.pid"),
        "mysql_port": 39181,
        "mysql_pid": 2001,
        "mysql_server_uuid": instance_id,
        "redis_dir": str(redis_dir),
        "redis_dir_resolved": str(redis_dir),
        "redis_port": 39182,
        "redis_pid": 32002,
        "redis_server_pid": 2002,
        "redis_run_id": "redis-run-expected",
        "allowed_redis_dbs": [0],
    }
    _publish_manifest(manifest_path, manifest_data)
    return manifest_path, manifest_data


def test_multidb_manifest_and_redis_db13_ownership_guards(tmp_path):
    """空多库清单、异根清单、未许可库号、端口复用与失锁均必须拒绝且零 FLUSHDB。"""
    from fixtures.resource_ownership import (
        ResourceOwnershipError,
        load_multidb_targets,
        owned_redis_database,
    )

    temp_root = tmp_path / "Temp"
    multidb_root = temp_root / "multidb"
    multidb_root.mkdir(parents=True)

    empty_manifest = multidb_root / "empty.json"
    empty_manifest.write_text("[]", encoding="utf-8")
    with pytest.raises(ResourceOwnershipError, match="非空列表"):
        load_multidb_targets(str(empty_manifest), repo_root=tmp_path)

    outside_manifest = tmp_path / "outside.json"
    outside_manifest.write_text(
        json.dumps(
            [
                {
                    "name": "postgresql",
                    "url": "postgresql+asyncpg://u:p@127.0.0.1:35432/native",
                    "run_id": "run_outside_01",
                    "resource_root": str(tmp_path),
                    "container_id": "cid1234567890",
                    "scope_id": "scope01",
                }
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ResourceOwnershipError, match="越出允许目录"):
        load_multidb_targets(str(outside_manifest), repo_root=tmp_path)

    manifest_path, manifest_data = _single_resource_manifest(tmp_path)
    flushes = []

    class FakeRedis:
        def __init__(self, *, run_id: str):
            self._run_id = run_id

        def config_get(self, key: str):
            return {"dir": manifest_data["redis_dir"]}

        def info(self, section: str):
            return {"run_id": self._run_id, "process_id": 2002, "tcp_port": 39182}

        def flushdb(self):
            flushes.append("flushdb")
            return True

        def close(self):
            pass

    # 库号 13 不在许可列表时直接拒绝，零 FLUSHDB。
    with pytest.raises(ResourceOwnershipError, match="不在许可列表"):
        with owned_redis_database(
            resource_value=str(manifest_path),
            db=13,
            purpose="multidb_disallowed_db",
            repo_root=tmp_path,
            redis_factory=lambda **kwargs: FakeRedis(run_id="redis-run-expected"),
        ):
            pass
    assert flushes == []

    # 开放库号 13 后，端口复用（run_id 不符）仍零 FLUSHDB。
    manifest_data["allowed_redis_dbs"] = [0, 13]
    _publish_manifest(manifest_path, manifest_data)
    with pytest.raises(ResourceOwnershipError, match="端口复用"):
        with owned_redis_database(
            resource_value=str(manifest_path),
            db=13,
            purpose="multidb_port_reuse",
            repo_root=tmp_path,
            redis_factory=lambda **kwargs: FakeRedis(run_id="redis-run-foreign"),
        ):
            pass
    assert flushes == []

    # 正常持锁进入后中途失锁，退出清理必须拒绝且不执行第二次 FLUSHDB。
    with pytest.raises(ResourceOwnershipError, match="独占锁"):
        with owned_redis_database(
            resource_value=str(manifest_path),
            db=13,
            purpose="multidb_lost_lock",
            repo_root=tmp_path,
            redis_factory=lambda **kwargs: FakeRedis(run_id="redis-run-expected"),
        ) as (_, _, lock):
            assert flushes == ["flushdb"]
            lock.release()
    assert flushes == ["flushdb"]


@pytest.mark.asyncio
async def test_business_client_resolves_credentials_from_primary_url_without_app_state():
    """不经 _business_app 装配的应用实例调用 _business_client 时，应按主库 URL 解析本轮测试凭据。"""
    from types import SimpleNamespace

    from fastapi import FastAPI
    from pydantic import SecretStr

    from framework.starter_database.config.database_settings import DatabaseSettings

    __tracebackhide__ = True
    primary_url = "postgresql+asyncpg://user:pass@127.0.0.1:35432/multidb_unit_lookup"
    expected_password = "Aa9!LookupOnly12"
    TestMultidbBusiness._CREDENTIALS_BY_URL[primary_url] = {
        "admin_password": expected_password,
        "demo_password": "Bb8@LookupDemo12",
        "default_client_secret": "Aa9!" + "a" * 60,
    }
    captured: list[dict] = []
    app = FastAPI()
    app.state.bootstrap = SimpleNamespace(
        definitions=SimpleNamespace(
            configuration=SimpleNamespace(
                get_config=lambda cls: (
                    SimpleNamespace(
                        sources=(
                            SimpleNamespace(role="replica", url=SecretStr("sqlite+aiosqlite://")),
                            SimpleNamespace(role="primary", url=SecretStr(primary_url)),
                        )
                    )
                    if cls is DatabaseSettings
                    else None
                )
            )
        )
    )

    @app.post("/admin-api/system/auth/login")
    async def _fake_login(body: dict):
        captured.append(body)
        return {"code": 0, "data": {"accessToken": "unit-token"}}

    try:
        async with TestMultidbBusiness._business_client(app) as client:
            if client.headers["Authorization"] != "Bearer unit-token":
                raise AssertionError("step=login code=TOKEN_MISMATCH")
        if captured != [{"username": "admin", "password": expected_password}]:
            raise AssertionError("step=login code=CREDENTIALS_MISMATCH")
    finally:
        TestMultidbBusiness._CREDENTIALS_BY_URL.pop(primary_url, None)


def test_resolve_release_sql_files_requires_exact_manifest(tmp_path):
    """七种方言的发布目录均须精确匹配 30 份 SQL；缺件或多余文件必须报错。"""
    sql_base = Path(__file__).resolve().parents[2] / "dushan-backend/sql"
    for dialect in ("mysql", "postgresql", "opengauss", "kingbase", "tidb", "oceanbase", "dm"):
        files = resolve_release_sql_files(sql_base / dialect)
        assert len(files) == 30, f"{dialect} 发布 SQL 数量不符：{len(files)}"
        assert [f"{p.parent.name}/{p.name}" for p in files] == list(RELEASE_SQL_FILES)

    sample = tmp_path / "dialect_ok"
    for relative in RELEASE_SQL_FILES:
        target = sample / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("-- stub\n", encoding="utf-8")
    assert len(resolve_release_sql_files(sample)) == 30

    (sample / "member/99_unexpected.sql").write_text("-- extra\n", encoding="utf-8")
    with pytest.raises(ValueError, match="未登记 SQL"):
        resolve_release_sql_files(sample)
    (sample / "member/99_unexpected.sql").unlink()

    (sample / "member/00_module_member.sql").unlink()
    with pytest.raises(FileNotFoundError, match="缺少发布 SQL 文件"):
        resolve_release_sql_files(sample)


def test_load_business_targets_rejects_explicit_empty_manifest_and_keeps_omission(tmp_path):
    """未配置环境变量时保留跳过占位；显式传空串或空数组清单时必须立即失败而非静默归零。"""
    from fixtures.resource_ownership import ResourceOwnershipError

    assert _load_business_targets(None) == [{"name": "unconfigured", "url": ""}]
    with pytest.raises(ResourceOwnershipError):
        _load_business_targets("", repo_root=tmp_path)

    empty_manifest = tmp_path / "Temp/multidb/empty-targets.json"
    empty_manifest.parent.mkdir(parents=True)
    empty_manifest.write_text("[]", encoding="utf-8")
    with pytest.raises(ResourceOwnershipError, match="非空列表"):
        _load_business_targets(str(empty_manifest), repo_root=tmp_path)


@pytest.mark.parametrize("mismatch", ["admin_run", "work_instance", "work_database", "cleanup"])
def test_managed_mysql_stops_on_ownership_mismatch(monkeypatch, tmp_path, mismatch):
    import hashlib
    from unittest.mock import MagicMock

    from fixtures import resource_ownership as ownership

    manifest_path, target = _single_resource_manifest(tmp_path)
    monkeypatch.setattr(ownership, "build_isolated_database_name", lambda *a, **k: "isolated")
    admin, work = MagicMock(), MagicMock()
    admin_cursor = admin.cursor.return_value.__enter__.return_value
    work_cursor = work.cursor.return_value.__enter__.return_value
    stamp = hashlib.sha256(f"{target['run_id']}:isolated".encode()).hexdigest()
    identity = (
        target["mysql_datadir"],
        target["mysql_port"],
        target["mysql_server_uuid"],
        target["mysql_pid_file"],
    )
    admin_run = "different" if mismatch == "admin_run" else target["run_id"]
    admin_row = (*identity, admin_run)
    admin_cursor.fetchone.side_effect = [
        admin_row,
        None,
        admin_row,
        None,
        ("foreign" if mismatch == "cleanup" else stamp, None),
        None,
    ]
    work_uuid = "instance-b" if mismatch == "work_instance" else target["mysql_server_uuid"]
    current = "other" if mismatch == "work_database" else "isolated"
    work_cursor.fetchone.side_effect = [
        (identity[0], identity[1], work_uuid, identity[3], target["run_id"]),
        None,
        (stamp, current),
        None,
    ]
    work_cursor.nextset.return_value = False
    source = tmp_path / "sample.sql"
    source.write_text("INSERT INTO sample VALUES (1)", encoding="utf-8")
    reason = {
        "admin_run": "实时 MySQL 运行标记与清单不符",
        "work_instance": "实时 MySQL 实例标识与清单不符",
        "work_database": "MySQL 工作连接当前库不匹配",
        "cleanup": "MySQL 库运行标记不匹配",
    }[mismatch]
    lease = None
    with pytest.raises(ownership.ResourceOwnershipError, match=reason):
        with ownership.owned_mysql_database(
            resource_value=str(manifest_path),
            default_prefix="example_",
            prefix_env=None,
            purpose="import",
            repo_root=tmp_path,
            sql_files=[source],
            connect_fn=lambda **kwargs: work if "database" in kwargs else admin,
        ) as handle:
            assert mismatch == "cleanup"
            lease = handle.lease
            assert lease.is_held()
    if mismatch == "cleanup":
        assert lease is not None and not lease.is_held()
    assert admin.close.call_count == 1
    assert work.close.call_count == (0 if mismatch == "admin_run" else 1)
    admin_sql = [call.args[0] for call in admin_cursor.execute.call_args_list]
    work_sql = [call.args[0] for call in work_cursor.execute.call_args_list]
    assert sum("mysql.dushan_test_run" in sql for sql in admin_sql) == (
        1 if mismatch == "admin_run" else 2
    )
    assert sum(sql.startswith("CREATE DATABASE") for sql in admin_sql) == int(
        mismatch != "admin_run"
    )
    assert sum(sql.startswith("INSERT") for sql in work_sql) == int(mismatch == "cleanup")
    assert sum(sql.startswith("DROP") for sql in admin_sql) == int(mismatch.startswith("work_"))


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["directory", "write"])
async def test_evidence_failure_leaves_database_available(tmp_path, monkeypatch, failure):
    import asyncio
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock

    module = sys.modules[__name__]
    root = tmp_path / "Temp/multidb"
    locks = root / "locks"
    locks.mkdir(parents=True)
    manifest = root / "resources.json"
    target = {
        "name": "mysql",
        "url": "mysql+aiomysql://localhost/native",
        "run_id": uuid4().hex,
        "resource_root": str(root),
        "lock_dir": str(locks),
    }
    _publish_manifest(manifest, [target])
    monkeypatch.setattr(module, "TARGETS_PATH", str(manifest))
    connect = Mock(side_effect=AssertionError("unexpected connection"))
    monkeypatch.setattr(module, "create_async_engine", connect)
    request = SimpleNamespace(param=target, node=SimpleNamespace(nodeid="offline"))
    factory = Mock()
    if failure == "directory":
        factory.mktemp.side_effect = OSError("directory")
    else:
        factory.mktemp.return_value = tmp_path

        def fail_write(path, data, *, encoding):
            assert path == tmp_path / "mysql.json"
            assert json.loads(data)["loaded"] == []
            raise OSError("write")

        monkeypatch.setattr(Path, "write_text", fail_write)

    async with asyncio.timeout(3):
        with pytest.raises(OSError, match=failure):
            async with TestMultidbBusiness._business_database(request, factory):
                pytest.fail("evidence was not written")
    factory.mktemp.assert_called_once_with("business-load")
    connect.assert_not_called()
    probe = ExclusiveResourceLock(
        locks / "multidb-mysql.lock",
        resource_root=root,
        run_id=target["run_id"],
        purpose="probe",
    )
    probe.acquire()
    probe.release()


@pytest.mark.parametrize(
    "failure", ["count", "driver", "create_user", "reconnect", "object", "container", "scope"]
)
async def test_activation_diagnostics_and_reconnected_cleanup(
    monkeypatch, tmp_path, failure, capsys, caplog
):
    import asyncio
    import hashlib
    import sys
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from fixtures.resource_ownership import ResourceOwnershipError

    module = sys.modules[__name__]
    monkeypatch.setattr(module, "build_isolated_database_name", lambda *a, **kw: "isolated")
    monkeypatch.setattr(
        module, "resolve_release_sql_files", lambda root: [Path(__file__)] * len(RELEASE_SQL_FILES)
    )
    monkeypatch.setattr(bcrypt, "hashpw", lambda *a: b"PRIVATE_FIXTURE_VALUE")
    dialect = "dm" if failure == "create_user" else "mysql"
    root = tmp_path / "Temp" / "multidb"
    root.mkdir(parents=True)
    run_id = uuid4().hex
    scope_id = hashlib.sha256(str(root).lower().encode()).hexdigest()[:12]
    published = {
        "tool": "multidb",
        "schema_version": 2,
        "name": dialect,
        "url": "dm://test@localhost/" if dialect == "dm" else "mysql+aiomysql://localhost/native",
        "resource_root": str(root),
        "instance_id": "instance-a",
        "run_id": run_id,
        "container_id": "container-a",
        "scope_id": scope_id,
    }
    tracking = {
        "schema_version": 2,
        "resource_root": str(root),
        "scope_id": scope_id,
        "containers": {dialect: {**published, "database": dialect, "initialized": True}},
    }
    manifest = root / "resources.json"
    _publish_manifest(root / "containers.json", tracking)
    _publish_manifest(manifest, [published])
    monkeypatch.setattr(module, "TARGETS_PATH", str(manifest))
    (target,) = _load_business_targets(TARGETS_PATH, repo_root=tmp_path)

    # 模拟清单已加载后容器被替换，必须在管理连接复验时拦截。
    if failure in {"container", "scope"}:
        tracking["containers"][dialect][failure + "_id"] = "not-owned"
        _publish_manifest(root / "containers.json", tracking)
    request = SimpleNamespace(param=target, node=SimpleNamespace(nodeid="offline"))
    admin, work, cleanup = AsyncMock(), AsyncMock(), AsyncMock()
    admin_engine, work_engine = MagicMock(), MagicMock()
    admin_engine.connect.side_effect = [
        MagicMock(__aenter__=AsyncMock(return_value=c)) for c in (admin, cleanup)
    ]
    work_engine.connect.return_value.__aenter__.return_value = work
    for engine in (admin_engine, work_engine):
        engine.dispose = AsyncMock()
    engines = iter((admin_engine, work_engine))
    monkeypatch.setattr(module, "create_async_engine", lambda *a, **kw: next(engines))
    driver = MagicMock()
    driver.cursor.return_value.__aenter__.return_value.nextset.return_value = False
    work.get_raw_connection.return_value = SimpleNamespace(driver_connection=driver)
    work.scalar.return_value = "offline"
    calls = []

    def reject_statement(statement):
        from sqlalchemy.exc import StatementError

        logging.getLogger("sqlalchemy.engine.Engine").warning("%s", statement)
        print(statement)
        raise StatementError(
            "PRIVATE_FIXTURE_VALUE", statement, {}, ValueError(), hide_parameters=True
        )

    if failure == "create_user":
        admin.exec_driver_sql.side_effect = reject_statement

    def execute(statement, parameters=None):
        calls.append((str(statement), parameters))
        if failure == "driver":
            reject_statement(str(statement))
        return SimpleNamespace(rowcount=0 if failure == "count" else 1)

    work.execute.side_effect = execute
    work.exec_driver_sql.return_value = SimpleNamespace(rowcount=0)
    stamp = hashlib.sha256(f"{run_id}:isolated".encode()).hexdigest()

    def verify(fn, target, *, database, owned_name=None):
        connection = MagicMock()
        identity = (
            "instance-b"
            if failure == "reconnect" and owned_name and database == "mysql"
            else "instance-a"
        )
        connection.exec_driver_sql.return_value.one.side_effect = [
            (identity, database),
            (run_id, "instance-a", "container-a", scope_id),
        ]
        wrong_marker = failure == "object" and owned_name and database == "mysql"
        connection.exec_driver_sql.return_value.scalar_one.return_value = (
            "foreign" if wrong_marker else stamp
        )
        fn(connection, target, database=database, owned_name=owned_name)

    for connection in (admin, work, cleanup):
        connection.run_sync.side_effect = verify
    error = (
        AssertionError if failure in {"count", "driver", "create_user"} else ResourceOwnershipError
    )
    entered = False
    with pytest.raises(error) as raised:
        async with (
            asyncio.timeout(10),
            TestMultidbBusiness._business_database(
                request, SimpleNamespace(mktemp=lambda name: tmp_path)
            ),
        ):
            entered = True
    created = failure in {"count", "driver", "reconnect", "object"}
    assert entered == (failure in {"reconnect", "object"})
    assert admin.run_sync.await_count == 1
    assert work.run_sync.await_count == int(created)
    assert cleanup.run_sync.await_count == int(created)
    assert admin_engine.dispose.await_count == 1
    assert work_engine.dispose.await_count == int(created)
    if failure in {"driver", "create_user"}:
        output = capsys.readouterr()
        report = str(raised.getrepr(style="short")) + caplog.text + output.out + output.err
        if any(
            item in report
            for item in ("PRIVATE_FIXTURE_VALUE", "CREATE USER", "UPDATE system_users")
        ):
            pytest.fail("数据库失败诊断包含原始语句或参数")
        if raised.value.__cause__ is not None or raised.value.__context__ is not None:
            pytest.fail("数据库诊断保留了原异常")
    if failure == "create_user":
        assert str(raised.value) == "dm step=create-user code=DRIVER_ERROR"
        assert admin.exec_driver_sql.await_count == 1
        assert not cleanup.exec_driver_sql.await_count
    elif failure in {"container", "scope"}:
        assert str(raised.value) == "容器跟踪记录与数据库目标不一致"
        admin.exec_driver_sql.assert_not_awaited()
    elif failure in {"reconnect", "object"}:
        assert str(raised.value) == (
            "实际数据库实例或当前库与清单不一致"
            if failure == "reconnect"
            else "待操作数据库不属于本次运行"
        )
        assert work.execute.await_count == 4
        assert cleanup.exec_driver_sql.await_count == 0
    else:
        assert work.execute.await_count == 1
        assert cleanup.exec_driver_sql.await_count == 1
        if not cleanup.exec_driver_sql.await_args.args[0].startswith("DROP DATABASE "):
            pytest.fail("激活失败后未回收本批数据库")
        assert "PRIVATE_FIXTURE_VALUE" not in str(raised.value)
        assert "UPDATE" not in str(raised.value)
        assert str(raised.value) == (
            "mysql step=1 rowcount=" + ("0" if failure == "count" else "unknown")
        )
        statement, params = calls[0]
        if "PRIVATE_FIXTURE_VALUE" in statement or "PRIVATE_FIXTURE_VALUE" not in params.values():
            pytest.fail("激活参数未独立绑定")


@pytest.mark.parametrize("status", [403, 200])
def test_business_errors_keep_response_private(status):
    from types import SimpleNamespace

    marker = uuid4().hex
    response = SimpleNamespace(
        status_code=status,
        json=lambda: {"code": 1, "data": marker},
        text=marker,
        request=SimpleNamespace(url=SimpleNamespace(path="/")),
    )
    with pytest.raises(AssertionError) as caught:
        TestMultidbBusiness._data(response)
    if marker in str(caught.getrepr(style="short")):
        pytest.fail("业务失败诊断包含响应内容")
    code = "UNEXPECTED_STATUS" if status == 403 else "BUSINESS_ERROR"
    assert str(caught.value) == f"step=http code={code}"

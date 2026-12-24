import asyncio
import importlib.util
import os
import shutil
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
import yaml
from httpx import ASGITransport, AsyncClient

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import bind_application_database, owned_mysql_checkout
from fixtures.resource_ownership import (
    bind_application_redis_flush,
    owned_mysql_database,
    owned_redis_database,
)

pytestmark = pytest.mark.asyncio(loop_scope="module")
PREFIX = "/admin-api/infra/cache/monitor"


def _load_infra_conftest():
    """按路径加载同目录 conftest 的初始化逻辑与宿主夹具，避免与后端同名包冲突。"""
    spec = importlib.util.spec_from_file_location(
        "module_infra_test_conftest", Path(__file__).with_name("conftest.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def multi_redis_resources():
    root = Path(__file__).resolve().parents[2]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL/Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")
    resource_value = os.environ["DUSHAN_SYSTEM_RESOURCES"]
    sql_files = [
        *sorted((root / "dushan-backend/sql/mysql/system").glob("*.sql")),
        *sorted((root / "dushan-backend/sql/mysql/infra").glob("*.sql")),
    ]
    with (
        owned_mysql_database(
            resource_value=resource_value,
            default_prefix="infra_cache_",
            purpose="module_infra_multi_redis",
            repo_root=root,
            sql_files=sql_files,
            include_redis_db=0,
        ) as db_handle,
        owned_redis_database(
            resource_value=resource_value,
            db=13,
            purpose="module_infra_multi_redis_secondary",
            repo_root=root,
        ) as (_, secondary_redis, secondary_lock),
    ):
        db_handle.credentials = _load_infra_conftest()._initialize_infra_test_credentials(
            db_handle[2]
        )
        yield db_handle, secondary_redis, secondary_lock


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def multi_redis_app(multi_redis_resources, tmp_path_factory):
    from server.starter_server import StarterServer

    db_handle, _, _ = multi_redis_resources
    resources, name, _ = db_handle
    values = ConfigFactory.values()
    folder = tmp_path_factory.mktemp("infra-multi-redis-config")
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
        snowflake_machine_id=924,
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
    models["cache"].update(
        enabled=True,
        host="127.0.0.1",
        port=resources["redis_port"],
        default_client="default",
        clients=[
            {"name": "default", "db": 0},
            {"name": "secondary", "db": 13},
        ],
    )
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
    app.state.test_credentials = db_handle.credentials
    async with app.router.lifespan_context(app):
        with bind_application_redis_flush(app, db_handle.lease):
            yield app


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def multi_redis_owner_client(multi_redis_app):
    async with AsyncClient(
        transport=ASGITransport(app=multi_redis_app), base_url="http://testserver"
    ) as client:
        login = (
            await client.post(
                "/admin-api/system/auth/login",
                json={
                    "username": multi_redis_app.state.test_credentials["admin_username"],
                    "password": multi_redis_app.state.test_credentials["admin_password"],
                },
            )
        ).json()
        assert login["code"] == 0, login
        client.headers["Authorization"] = "Bearer " + login["data"]["accessToken"]
        yield client


async def test_two_redis_dbs_isolate_single_key_delete_and_db_flush_and_reject_invalid_targets(
    multi_redis_app,
    multi_redis_resources,
    multi_redis_owner_client,
):
    from framework.starter_cache.core.cache_manager import CacheManager

    db_handle, secondary_sync, secondary_lock = multi_redis_resources
    db_handle.lease.assert_redis_exclusive(0)
    secondary_lock.assert_held()

    application = multi_redis_app.state.application_context
    with application.execution():
        manager = application.container.get(CacheManager)
        default_client = manager.get_client("default")
        secondary_client = manager.get_client("secondary")

    same_key = "multi:shared:key"
    group_same_key = "multi:bykey:shared"
    sentinel_key = "sentinel:secondary:keep"

    await default_client.mset({same_key: "from-default", group_same_key: "bykey-default"})
    await secondary_client.mset(
        {
            same_key: "from-secondary",
            group_same_key: "bykey-secondary",
            sentinel_key: "untouched",
        }
    )

    # 1. 详情响应绑定精确 dbName 与原始 key。
    detail_default = (
        await multi_redis_owner_client.get(
            PREFIX + "/key-detail", params={"dbName": "default", "key": same_key}
        )
    ).json()
    detail_secondary = (
        await multi_redis_owner_client.get(
            PREFIX + "/key-detail", params={"dbName": "secondary", "key": same_key}
        )
    ).json()
    assert detail_default["code"] == 0, detail_default
    assert detail_default["data"]["dbName"] == "default"
    assert detail_default["data"]["key"] == same_key
    assert detail_default["data"]["value"] == "from-default"
    assert detail_secondary["code"] == 0, detail_secondary
    assert detail_secondary["data"]["dbName"] == "secondary"
    assert detail_secondary["data"]["key"] == same_key
    assert detail_secondary["data"]["value"] == "from-secondary"

    # 2. 单键删除仅作用目标库，旁库同名键与哨兵不变。
    del_resp = (
        await multi_redis_owner_client.delete(
            PREFIX + "/delete-key", params={"dbName": "default", "key": same_key}
        )
    ).json()
    assert del_resp["code"] == 0 and del_resp["data"] is True, del_resp
    assert await default_client.get(same_key) is None
    assert await secondary_client.get(same_key) == "from-secondary"
    assert secondary_sync.get(sentinel_key) == "untouched"

    # 3. clear-cache-key 缺目标或用旧字段名被拒绝；按精确键删除返回真实数量，通配符不误删、无匹配返回 0。
    missing_db_key = await multi_redis_owner_client.delete(
        PREFIX + "/clear-cache-key", params={"cacheKey": group_same_key}
    )
    assert missing_db_key.status_code == 422 or missing_db_key.json()["code"] != 0
    assert await default_client.get(group_same_key) == "bykey-default"
    assert await secondary_client.get(group_same_key) == "bykey-secondary"

    # 传入通配符文本时按字面键结算，无匹配返回 0 且不误删真实键。
    wildcard_miss = (
        await multi_redis_owner_client.delete(
            PREFIX + "/clear-cache-key",
            params={"dbName": "default", "cacheKey": "multi:bykey:*"},
        )
    ).json()
    assert wildcard_miss["code"] == 0 and wildcard_miss["data"] == 0, wildcard_miss
    assert await default_client.get(group_same_key) == "bykey-default"
    assert await secondary_client.get(group_same_key) == "bykey-secondary"

    scoped_key_del = (
        await multi_redis_owner_client.delete(
            PREFIX + "/clear-cache-key",
            params={"dbName": "default", "cacheKey": group_same_key},
        )
    ).json()
    assert scoped_key_del["code"] == 0 and scoped_key_del["data"] == 1, scoped_key_del
    assert await default_client.get(group_same_key) is None
    assert await secondary_client.get(group_same_key) == "bykey-secondary"
    assert secondary_sync.get(sentinel_key) == "untouched"

    # 再次删除不存在的键返回真实数量 0，delete-key 同样返回 False。
    repeat_miss = (
        await multi_redis_owner_client.delete(
            PREFIX + "/clear-cache-key",
            params={"dbName": "default", "cacheKey": group_same_key},
        )
    ).json()
    assert repeat_miss["code"] == 0 and repeat_miss["data"] == 0, repeat_miss
    delete_miss = (
        await multi_redis_owner_client.delete(
            PREFIX + "/delete-key",
            params={"dbName": "default", "key": group_same_key},
        )
    ).json()
    assert delete_miss["code"] == 0 and delete_miss["data"] is False, delete_miss

    # 3.5 db-keys 游标分页与截断标志：小上限返回 truncated=True 和非零游标，续扫直至完成。
    paged_keys = {f"scan:page:{idx:03d}": str(idx) for idx in range(60)}
    await secondary_client.mset(paged_keys)
    try:
        collected: set[str] = set()
        cursor = "0"
        saw_truncated = False
        for _ in range(100):
            page_resp = (
                await multi_redis_owner_client.get(
                    PREFIX + "/db-keys",
                    params={
                        "dbName": "secondary",
                        "pattern": "scan:page:*",
                        "cursor": cursor,
                        "limit": 5,
                    },
                )
            ).json()
            assert page_resp["code"] == 0, page_resp
            collected.update(page_resp["data"]["keys"])
            cursor = page_resp["data"]["cursor"]
            if page_resp["data"]["truncated"]:
                saw_truncated = True
                assert cursor != "0"
            else:
                assert cursor == "0"
                break
        assert collected == set(paged_keys)
        assert saw_truncated is True
    finally:
        for key in paged_keys:
            await secondary_client.unlink(key)

    # 4. clear-cache-all 缺目标、未知目标、缺 CLEAR 确认均被拒绝，两库均无变化。
    await default_client.set(same_key, "reseeded-default")
    for bad_params in (
        {},
        {"dbName": "default"},
        {"dbName": "default", "confirmation": "WRONG"},
        {"dbName": "unknown", "confirmation": "CLEAR"},
    ):
        rejected = await multi_redis_owner_client.delete(
            PREFIX + "/clear-cache-all", params=bad_params
        )
        assert rejected.status_code == 422 or rejected.json()["code"] != 0, bad_params
    assert await default_client.get(same_key) == "reseeded-default"
    assert await secondary_client.get(same_key) == "from-secondary"
    assert secondary_sync.get(sentinel_key) == "untouched"

    # 5. 普通身份（非超管）访问详情、单键删除与清库均被拒绝，两库无变化。
    username = "ordinary" + uuid4().hex[:8]
    created = (
        await multi_redis_owner_client.post(
            "/admin-api/system/user/create",
            json={"username": username, "nickname": "Ordinary", "password": "CacheUser123!"},
        )
    ).json()
    assert created["code"] == 0, created
    async with AsyncClient(
        transport=ASGITransport(app=multi_redis_app), base_url="http://testserver"
    ) as ordinary_client:
        login = (
            await ordinary_client.post(
                "/admin-api/system/auth/login",
                json={"username": username, "password": "CacheUser123!"},
            )
        ).json()
        assert login["code"] == 0, login
        ordinary_client.headers["Authorization"] = "Bearer " + login["data"]["accessToken"]
        for method, path, params in (
            ("GET", "/key-detail", {"dbName": "default", "key": same_key}),
            ("DELETE", "/delete-key", {"dbName": "default", "key": same_key}),
            ("DELETE", "/clear-cache-key", {"dbName": "default", "cacheKey": same_key}),
            ("DELETE", "/clear-cache-all", {"dbName": "default", "confirmation": "CLEAR"}),
        ):
            denied = (await ordinary_client.request(method, PREFIX + path, params=params)).json()
            assert denied["code"] != 0, (method, path, denied)
    assert await default_client.get(same_key) == "reseeded-default"
    assert await secondary_client.get(same_key) == "from-secondary"
    assert secondary_sync.get(sentinel_key) == "untouched"

    # 6. 清空 default 后，default 被清空，secondary 同名键与哨兵完全保留。
    db_handle.lease.assert_redis_exclusive(0)
    previous_lease = multi_redis_app.state.job.lease
    flush_resp = (
        await multi_redis_owner_client.delete(
            PREFIX + "/clear-cache-all",
            params={"dbName": "default", "confirmation": "CLEAR"},
        )
    ).json()
    assert flush_resp["code"] == 0 and flush_resp["data"] is True, flush_resp
    assert await default_client.get(same_key) is None
    assert await secondary_client.get(same_key) == "from-secondary"
    assert await secondary_client.get(group_same_key) == "bykey-secondary"
    assert secondary_sync.get(sentinel_key) == "untouched"

    async with asyncio.timeout(25):
        while (
            multi_redis_app.state.job.lease is previous_lease
            or multi_redis_app.state.job.phase != "running"
            or multi_redis_app.state.mq.resources()["recovering_consumers"]
        ):
            await asyncio.sleep(0.05)


async def test_multi_db_isolation_binds_application_context_before_resolving_cache_manager(
    config_dir,
):
    """离线使用真实 ApplicationContext 与 DiContainer，验证多库隔离测试在执行上下文内解析容器并跑通全部断言。"""
    from types import SimpleNamespace

    from fastapi import FastAPI, Request
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse

    from framework.common.exception import IllegalArgumentException
    from framework.common.page import PageSettings
    from framework.starter_cache.config.cache_settings import CacheSettings
    from framework.starter_cache.core.cache_manager import CacheManager
    from framework.starter_cache.core.cache_resource_snapshot import CacheResourceSnapshot
    from framework.starter_cache.definitions.enums.cache_lifecycle_phase_enum import (
        CacheLifecyclePhaseEnum,
    )
    from framework.starter_config.provider.bootstrap_config_provider import (
        BootstrapConfigProvider,
    )
    from framework.starter_config.provider.config_provider import ConfigProvider
    from framework.starter_di.config.di_settings import DiSettings
    from framework.starter_di.context.application_context import ApplicationContext
    from framework.starter_di.core.di_container import DiContainer
    from framework.starter_di.definitions.constants.di_error_codes import DiErrorCodes
    from framework.starter_di.exception.di_exception import DiException
    from module_infra.controller.admin.cache.cache_monitor_controller import (
        cache_monitor_controller,
    )
    from module_infra.dal.cache.cache.cache_monitor_dao import CacheMonitorDAO
    from module_infra.service.cache.cache_service import CacheService
    from module_infra.service.cache.cache_service_impl import CacheServiceImpl
    from module_system.controller.admin.auth.vo.auth.auth_login_req_vo import AuthLoginReqVO
    from module_system.controller.admin.user.vo.user.user_create_req_vo import UserCreateReqVO

    class InMemoryAsyncRedis:
        def __init__(self, store: dict[str, str], on_flush=None):
            self.store = store
            self._on_flush = on_flush

        async def mset(self, mapping: dict[str, str]):
            self.store.update(mapping)
            return True

        async def set(self, key: str, value: str):
            self.store[key] = value
            return True

        async def get(self, key: str):
            return self.store.get(key)

        async def type(self, key: str):
            return "string" if key in self.store else "none"

        async def ttl(self, key: str):
            return -1 if key in self.store else -2

        async def getrange(self, key: str, start: int, end: int):
            return self.store[key][start : end + 1]

        async def strlen(self, key: str):
            return len(self.store[key])

        async def unlink(self, *keys: str):
            removed = 0
            for key in keys:
                if key in self.store:
                    del self.store[key]
                    removed += 1
            return removed

        async def scan(self, cursor: int = 0, match: str = "*", count: int = 200):
            import fnmatch

            ordered = sorted(self.store.keys())
            start = int(cursor)
            end = min(len(ordered), start + max(1, count))
            chunk = [key for key in ordered[start:end] if fnmatch.fnmatchcase(key, match)]
            next_cursor = 0 if end >= len(ordered) else end
            return next_cursor, chunk

        async def flushdb(self, *, asynchronous: bool = False):
            self.store.clear()
            if self._on_flush is not None:
                self._on_flush()
            return True

    default_store: dict[str, str] = {}
    secondary_store: dict[str, str] = {}
    job_state = SimpleNamespace(lease=object(), phase="running")

    def reelect_job_lease():
        job_state.lease = object()

    clients = {
        "default": InMemoryAsyncRedis(default_store, on_flush=reelect_job_lease),
        "secondary": InMemoryAsyncRedis(secondary_store),
    }

    cache_settings = CacheSettings(
        **{
            **ConfigFactory.values()["config"]["models"]["cache"],
            "enabled": True,
            "default_client": "default",
            "clients": [
                {"name": "default", "db": 0},
                {"name": "secondary", "db": 13},
            ],
        }
    )
    cache_manager = CacheManager()
    cache_manager._settings = cache_settings
    cache_manager._phase = CacheLifecyclePhaseEnum.READY
    cache_manager._active = CacheResourceSnapshot(clients=clients)

    dao = CacheMonitorDAO()
    dao.manager = cache_manager
    dao.settings = cache_settings

    service = CacheServiceImpl()
    service.monitor = dao
    service.settings = cache_settings
    service.pages = PageSettings(**ConfigFactory.values()["page"])

    provider = ConfigProvider(BootstrapConfigProvider.load(config_dir(), environ={}), [])
    application = ApplicationContext(
        DiContainer(
            (),
            configuration=provider,
            settings=ConfigFactory.build(DiSettings, "di"),
            enabled_modules=frozenset(),
            instances={CacheManager: cache_manager, CacheService: service},
        )
    )
    await application.startup()
    application.mark_ready()
    try:
        # 确认未绑定应用执行上下文时，真实 DI 容器仍严格抛 CONTEXT_MISSING（未放宽校验）。
        with pytest.raises(DiException) as missing:
            application.container.get(CacheManager)
        assert missing.value.error_code == DiErrorCodes.CONTEXT_MISSING

        app = FastAPI()
        app.state.application_context = application
        app.state.job = job_state
        app.state.mq = SimpleNamespace(resources=lambda: {"recovering_consumers": []})
        ordinary_users: dict[str, str] = {}

        @app.middleware("http")
        async def bind_execution_and_role(request: Request, call_next):
            if request.url.path.startswith(PREFIX):
                if request.headers.get("Authorization") != "Bearer owner-token":
                    return JSONResponse({"code": 403, "msg": "仅超级管理员可访问"})
            with application.execution():
                return await call_next(request)

        @app.exception_handler(IllegalArgumentException)
        async def handle_illegal_argument(_request: Request, exc: IllegalArgumentException):
            return JSONResponse({"code": 400, "msg": str(exc)})

        @app.exception_handler(RequestValidationError)
        async def handle_validation_error(_request: Request, exc: RequestValidationError):
            return JSONResponse(
                status_code=422,
                content={"code": 422, "message": "请求参数不正确", "detail": str(exc.errors())},
            )

        @app.post("/admin-api/system/user/create")
        async def create_user(req_vo: UserCreateReqVO):
            ordinary_users[req_vo.username] = req_vo.password
            return {"code": 0, "data": 2001}

        @app.post("/admin-api/system/auth/login")
        async def login_user(req_vo: AuthLoginReqVO):
            if ordinary_users.get(req_vo.username) == req_vo.password:
                return {"code": 0, "data": {"accessToken": "ordinary-token"}}
            return {"code": 401, "msg": "账号或密码错误"}

        app.include_router(cache_monitor_controller, prefix="/admin-api/infra")

        lease = SimpleNamespace(assert_redis_exclusive=lambda db: None)
        db_handle = SimpleNamespace(lease=lease)
        secondary_sync = SimpleNamespace(get=lambda key: secondary_store.get(key))
        secondary_lock = SimpleNamespace(assert_held=lambda: None)

        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
            headers={"Authorization": "Bearer owner-token"},
        ) as owner_client:
            await test_two_redis_dbs_isolate_single_key_delete_and_db_flush_and_reject_invalid_targets(
                app,
                (db_handle, secondary_sync, secondary_lock),
                owner_client,
            )
        assert default_store == {}
        assert secondary_store == {
            "multi:shared:key": "from-secondary",
            "multi:bykey:shared": "bykey-secondary",
            "sentinel:secondary:keep": "untouched",
        }
    finally:
        await application.shutdown()
        provider.close()


@pytest.mark.parametrize("host", ["infra", "multi"])
@pytest.mark.parametrize(
    ("fault", "error"),
    [
        ("foreign", "端口复用"),
        ("disconnect", "Redis step=connect code=DISCONNECTED"),
        ("lost_reply", "Redis step=flush code=RESULT_UNKNOWN"),
        ("lock", "lost lock"),
        ("wrong_db", "field=db"),
        ("switch_second", "端口复用"),
        ("ok", None),
    ],
)
async def test_http_clear_checks_the_borrowed_connection_before_flushing(
    tmp_path, tmp_path_factory, monkeypatch, host, fault, error
):
    """两个宿主均走实际 HTTP 路由、服务和 DAO，仅用内存替身模拟连接换端与丢回执。"""
    from contextlib import aclosing, nullcontext
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    from fastapi import FastAPI
    from redis.asyncio import Connection, Redis
    from redis.asyncio.retry import Retry
    from redis.backoff import NoBackoff
    from redis.exceptions import TimeoutError as RedisTimeoutError

    from fixtures.http_route_coverage import HttpRouteCoverage
    from fixtures.resource_ownership import (
        OwnedDatabaseHandle,
        ResourceLease,
        ResourceOwnershipError,
    )
    from framework.starter_cache.core.cache_manager import CacheManager
    from module_infra.controller.admin.cache.cache_monitor_controller import (
        cache_monitor_controller,
    )
    from module_infra.dal.cache.cache.cache_monitor_dao import CacheMonitorDAO
    from module_infra.service.cache.cache_service import CacheService
    from module_infra.service.cache.cache_service_impl import CacheServiceImpl
    from server.starter_server import StarterServer

    root = tmp_path / "Temp" / "resources"
    directory = root / "redis"
    directory.mkdir(parents=True)
    resources = dict(
        resource_root=str(root),
        redis_dir=str(directory),
        redis_dir_resolved=str(directory),
        redis_port=6399,
        redis_server_pid=123,
        redis_run_id="local",
        allowed_redis_dbs=[0, 13],
        mysql_server_uuid="mysql",
        run_id="run_test",
        mysql_port=3306,
        mysql_bin=str(tmp_path),
    )
    sync_client = Mock()
    sync_client.config_get.return_value = {"dir": str(directory)}
    sync_client.info.return_value = dict(run_id="local", process_id=123, tcp_port=6399)
    lock = Mock(spec=["assert_held"])
    lease = ResourceLease(
        resources=resources,
        repo_root=tmp_path,
        redis_db=0,
        redis_lock=lock,
        redis_factory=Mock(return_value=sync_client),
    )
    handle = OwnedDatabaseHandle(resources, "owned", None, lease=lease)
    handle.credentials = {}
    marker = uuid4().hex
    peer = "A"
    commands = []
    connection = Connection(db=13 if fault == "wrong_db" else 0, retry=Retry(NoBackoff(), 0))
    writer = Mock(drain=AsyncMock(), wait_closed=AsyncMock())
    connection._reader, connection._writer = Mock(), writer

    async def reconnect():
        nonlocal peer
        peer = "B"
        connection._reader, connection._writer = Mock(), writer

    connection._connect = reconnect
    connection.on_connect_check_health = AsyncMock()
    send = connection.send_command

    async def record(*args, **kwargs):
        await send(*args, **kwargs)
        commands.append((peer, *args))

    async def reply(**kwargs):
        command = commands[-1][1]
        if command == "CONFIG GET":
            return ["dir", str(directory)]
        if command == "INFO":
            if fault == "disconnect":
                connection._reader = connection._writer = None
            if fault == "lock":
                lock.assert_held.side_effect = ResourceOwnershipError("lost lock")
            run = "local" if peer == "A" else marker
            return f"run_id:{run}\r\nprocess_id:123\r\ntcp_port:6399\r\n"
        assert command == "FLUSHDB"
        if fault == "lost_reply":
            raise RedisTimeoutError(marker)
        return "OK"

    connection.send_command = record
    connection.read_response = reply
    client = Redis()
    pool = client.connection_pool
    pool.get_connection = AsyncMock(return_value=connection)
    pool.release = AsyncMock()
    manager = SimpleNamespace(get_client={"default": client}.__getitem__)
    service = CacheServiceImpl()
    service.settings = SimpleNamespace(clients=[SimpleNamespace(name="default")])
    service.monitor = CacheMonitorDAO()
    service.monitor.manager = manager
    app = FastAPI()
    app.include_router(cache_monitor_controller, prefix="/admin-api/infra")
    app.state.application_context = SimpleNamespace(
        execution=nullcontext,
        container=SimpleNamespace(get={CacheManager: manager, CacheService: service}.__getitem__),
    )
    monkeypatch.setattr(StarterServer, "create_app", lambda **kw: app)
    monkeypatch.setattr(shutil, "which", lambda *args, **kwargs: str(tmp_path / "unused"))
    monkeypatch.setattr(HttpRouteCoverage, "register", lambda app: None)
    if host == "infra":
        fixture = _load_infra_conftest().infra_app.__wrapped__(handle, tmp_path_factory)
    else:
        fixture = multi_redis_app.__wrapped__((handle, None, None), tmp_path_factory)
    original_flush = client.flushdb
    original_connect = connection.connect_check_health
    original_retry = connection.retry
    async with (
        asyncio.timeout(10),
        client,
        aclosing(fixture),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as http,
    ):
        await anext(fixture)
        lease.assert_redis_exclusive(0)
        sync_client.close.assert_called_once()

        async def clear():
            return await http.delete(
                PREFIX + "/clear-cache-all",
                params={"dbName": "default", "confirmation": "CLEAR"},
            )

        if fault in ("ok", "switch_second"):
            result = (await clear()).json()
            assert result["code"] == 0 and result["data"] is True
        if fault in ("foreign", "switch_second"):
            # 同步会话已关闭，应用池这次借到的是同一地址上的 B。
            peer = "B"
        if error is not None:
            with pytest.raises(ResourceOwnershipError, match=error) as caught:
                await clear()
                pytest.fail(f"清库未被阻止，命令序列 {commands}")
            assert marker not in str(caught.value)

    assert client.flushdb == original_flush
    assert connection.connect_check_health == original_connect
    assert connection.retry is original_retry
    pool.release.assert_awaited_with(connection)
    borrows = 2 if fault == "switch_second" else 1
    assert pool.get_connection.await_count == pool.release.await_count == borrows
    assert peer == ("B" if fault in ("foreign", "switch_second") else "A")
    expected = []
    if fault not in ("wrong_db", "foreign"):
        expected.extend([("A", "CONFIG GET", "dir"), ("A", "INFO", "server")])
    if fault in ("ok", "switch_second", "lost_reply"):
        expected.append(("A", "FLUSHDB", b"ASYNC"))
    if fault in ("foreign", "switch_second"):
        expected.extend([("B", "CONFIG GET", "dir"), ("B", "INFO", "server")])
    assert commands == expected

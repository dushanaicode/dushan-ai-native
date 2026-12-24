import asyncio
import json
import os
from collections.abc import Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from functools import partial
from pathlib import Path
from threading import get_ident
from typing import Any
from unittest.mock import patch
from weakref import WeakSet

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.schema import sort_tables

from fixtures.resource_ownership import (
    ensure_within_controlled_temp,
    quote_database_identifier,
    schema_marker_sql,
    validate_database_owner,
    verify_database_checkout,
    verify_live_database,
)

# 外部数据库目标名到允许的 URL 后端及 SQLAlchemy 引擎方言名映射。
EXTERNAL_DATABASE_URL_BACKENDS: dict[str, frozenset[str]] = {
    "mysql": frozenset({"mysql"}),
    "tidb": frozenset({"mysql", "tidb"}),
    "oceanbase": frozenset({"oceanbase"}),
    "postgresql": frozenset({"postgresql"}),
    "opengauss": frozenset({"opengauss"}),
    "kingbase": frozenset({"kingbase"}),
    "dm": frozenset({"dm"}),
}
EXTERNAL_DATABASE_ENGINE_DIALECTS: dict[str, frozenset[str]] = {
    "mysql": frozenset({"mysql"}),
    "tidb": frozenset({"mysql", "tidb"}),
    "oceanbase": frozenset({"oceanbase", "mysql"}),
    "postgresql": frozenset({"postgresql"}),
    "opengauss": frozenset({"opengauss", "postgresql"}),
    "kingbase": frozenset({"kingbase"}),
    "dm": frozenset({"dm"}),
}


def _validate_external_target_url(name: str, raw_url: Any, *, source: str) -> str:
    if name not in EXTERNAL_DATABASE_URL_BACKENDS:
        raise ValueError(
            f"{source} 的方言名称不受支持（允许：{sorted(EXTERNAL_DATABASE_URL_BACKENDS)}）"
        )
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValueError(f"{source}（{name}）缺少非空连接地址 url，禁止回退到 SQLite")
    cleaned = raw_url.strip()
    try:
        parsed = make_url(cleaned)
    except (ArgumentError, ValueError):
        raise ValueError(f"{source}（{name}）的 url 格式非法") from None
    backend = parsed.get_backend_name()
    allowed_backends = EXTERNAL_DATABASE_URL_BACKENDS[name]
    if backend == "sqlite" or backend not in allowed_backends:
        raise ValueError(f"{source}（{name}）的 url 方言不匹配：期望 {sorted(allowed_backends)}")
    return cleaned


def _external_target(entry: Any, source: str) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise ValueError(f"{source} 必须为 JSON 对象")
    if "name" not in entry or not isinstance(entry["name"], str) or not entry["name"].strip():
        raise ValueError(f"{source} 缺少非空 name")
    name = entry["name"].strip()
    if "url" not in entry:
        raise ValueError(f"{source} 缺少非空连接地址 url")
    cleaned_url = _validate_external_target_url(name, entry["url"], source=source)
    try:
        validate_database_owner(entry)
    except ValueError as error:
        raise ValueError(f"{source} 配置错误：{error}") from None
    if "container_id" in entry or "scope_id" in entry:
        for key in ("resource_root", "container_id", "scope_id"):
            if key not in entry or not isinstance(entry[key], str) or not entry[key].strip():
                raise ValueError(f"{source} 容器目标缺少非空 {key}")
        ensure_within_controlled_temp(Path(entry["resource_root"]), label="数据库容器根目录")
    return {**entry, "name": name, "url": cleaned_url}


def load_database_targets(raw: str | None = None) -> list[dict[str, Any]]:
    """加载数据库测试目标清单：省略外部清单时仅保留内建 SQLite，显式外部目标在入口严格校验。"""
    source = (
        os.environ["DUSHAN_DATABASE_TEST_URLS"]
        if raw is None and "DUSHAN_DATABASE_TEST_URLS" in os.environ
        else raw
    )
    targets: list[dict[str, Any]] = [{"name": "sqlite", "url": None}]
    if source is None:
        return targets
    if not isinstance(source, str) or not source.strip():
        raise ValueError("DUSHAN_DATABASE_TEST_URLS 不能为空字符串")
    try:
        parsed = json.loads(source)
    except json.JSONDecodeError:
        raise ValueError("DUSHAN_DATABASE_TEST_URLS 不是合法的 JSON") from None
    if not isinstance(parsed, list) or len(parsed) == 0:
        raise ValueError("DUSHAN_DATABASE_TEST_URLS 显式提供时必须为非空 JSON 数组")
    seen_names: set[str] = {"sqlite"}
    for index, entry in enumerate(parsed):
        target = _external_target(entry, f"DUSHAN_DATABASE_TEST_URLS 外部数据库目标 #{index}")
        if target["name"] in seen_names:
            raise ValueError(f"外部数据库目标 #{index} 名称重复或与内建目标冲突")
        seen_names.add(target["name"])
        targets.append(target)
    return targets


def security_mysql_target(raw: str) -> dict[str, Any]:
    try:
        entry = json.loads(raw)
    except json.JSONDecodeError:
        raise ValueError("DUSHAN_SECURITY_MYSQL 不是合法的 JSON") from None
    target = _external_target(entry, "DUSHAN_SECURITY_MYSQL")
    url = make_url(target["url"])
    if target["name"] != "mysql" or not url.host or not url.database:
        raise ValueError("DUSHAN_SECURITY_MYSQL 必须指定 MySQL 主机和数据库")
    return target


def resolve_database_target_url(target: Mapping[str, Any], sqlite_path: Path) -> str:
    """只允许内建 sqlite 哨兵（name=='sqlite' 且 url is None）使用本地临时 SQLite。"""
    if not isinstance(target, Mapping):
        raise TypeError(f"数据库目标必须为映射对象，实际为 {type(target).__name__}")
    if "name" not in target or not isinstance(target["name"], str) or not target["name"].strip():
        raise ValueError("数据库目标缺少非空 name")
    if "url" not in target:
        raise ValueError(f"数据库目标 {target['name']!r} 缺少 url 字段")
    name = target["name"].strip()
    url = target["url"]
    if name == "sqlite":
        if url is not None:
            raise ValueError("内建 sqlite 目标的 url 必须为 None")
        return f"sqlite+aiosqlite:///{sqlite_path.as_posix()}"
    cleaned = _validate_external_target_url(name, url, source="外部数据库目标")
    validate_database_owner(target)
    if target not in TARGETS:
        raise ValueError("外部数据库目标未在 DUSHAN_DATABASE_TEST_URLS 登记")
    return cleaned


def assert_engine_matches_target(target: Mapping[str, Any], engine: Any) -> None:
    """断言已创建的异步引擎方言与目标声明一致，防止外部目标意外落到 SQLite 或错误方言。"""
    name = target["name"].strip()
    actual_dialect = engine.dialect.name
    actual_backend = engine.url.get_backend_name()
    if name == "sqlite":
        if actual_dialect != "sqlite" or actual_backend != "sqlite":
            raise AssertionError(
                f"内建 sqlite 目标实际连到非 sqlite 引擎：dialect={actual_dialect!r}, backend={actual_backend!r}"
            )
        return
    allowed_backends = EXTERNAL_DATABASE_URL_BACKENDS[name]
    allowed_dialects = EXTERNAL_DATABASE_ENGINE_DIALECTS[name]
    if actual_backend not in allowed_backends or actual_dialect not in allowed_dialects:
        raise AssertionError(
            f"外部数据库目标 {name!r} 实际引擎不匹配："
            f"backend={actual_backend!r} (期望 {sorted(allowed_backends)}), "
            f"dialect={actual_dialect!r} (期望 {sorted(allowed_dialects)})"
        )


# 实例清单放在测试根目录而不是 starter_database/conftest.py：用例目录之间没有包隔离，
# `from conftest import X` 会被任意同级 conftest.py 抢占，新增带 conftest 的目录会让整组用例收集失败。
# sqlite 始终可用；其余真实实例由运行脚本通过环境变量注入，没有就只跑 sqlite。
TARGETS = load_database_targets()


_bound_engines: WeakSet[Engine] = WeakSet()


def bind_database_engine(engine: Engine, checkout) -> None:
    if checkout is not None:
        event.listen(engine, "engine_connect", checkout)
        _bound_engines.add(engine)


def _verify_external_connection(connection) -> None:
    # 独立夹具已在自己的引擎上绑定目标，框架清单即使 URL 相同也不能代它核验。
    if connection.engine in _bound_engines:
        return
    url = connection.engine.url
    for target in TARGETS[1:]:
        if url == make_url(target["url"]):
            database = url.username if target["name"] == "dm" else url.database
            verify_database_checkout(connection, target, database=database)
            return


if len(TARGETS) > 1:
    # 同一目标的夹具引擎和应用连接池分别取连接，每次取用都要核实。
    event.listen(Engine, "engine_connect", _verify_external_connection)


def database_checkout(target, *, schema=None):
    if target["name"] == "sqlite":
        return None
    url = make_url(target["url"])
    database = url.username if target["name"] == "dm" else url.database
    return partial(verify_database_checkout, target=dict(target), database=database, schema=schema)


def owned_mysql_checkout(resources, name):
    target = {
        "name": "mysql",
        "instance_id": resources["mysql_server_uuid"],
        "run_id": resources["run_id"],
    }
    return partial(
        verify_database_checkout, target=target, database=name, owned_name=name, managed_mysql=True
    )


def owned_mysql_engine(resources, name):
    engine = create_engine(
        f"mysql+pymysql://root@127.0.0.1:{resources['mysql_port']}/{name}?charset=utf8mb4"
    )
    bind_database_engine(engine, owned_mysql_checkout(resources, name))
    return engine


@asynccontextmanager
async def verified_lifespan(lifespan, checkout):
    """只在当前应用启动时给其主库引擎登记核验，首次探测与后续重连都经过它。"""
    from framework.starter_database.connection.connection_factory import ConnectionFactory

    if checkout is None:
        async with lifespan as state:
            yield state
        return
    create = ConnectionFactory.create
    startup_thread = get_ident()
    startup_task = asyncio.current_task()

    def create_bound(source, settings):
        engine = create(source, settings)
        # 工厂在启动期间临时替换，其他宿主的线程和任务仍使用各自的引擎。
        if (
            get_ident() == startup_thread
            and asyncio.current_task() is startup_task
            and source.role == "primary"
        ):
            bind_database_engine(engine.sync_engine, checkout)
        return engine

    async with AsyncExitStack() as stack:
        with patch.object(ConnectionFactory, "create", staticmethod(create_bound)):
            state = await stack.enter_async_context(lifespan)
        yield state


def bind_application_database(app, checkout):
    if checkout is None:
        return
    lifespan = app.router.lifespan_context
    app.router.lifespan_context = lambda application: verified_lifespan(
        lifespan(application), checkout
    )


@asynccontextmanager
async def owned_postgres_schema(target, lock, name, tables):
    """建模式、写标记与建表一起提交，清理前在执行 DROP 的连接复核归属。"""
    url = make_url(target["url"])
    quoted = quote_database_identifier(name, "postgresql")
    lock.acquire()
    try:
        engine = create_async_engine(url)
        try:
            async with engine.begin() as conn:
                lock.assert_held()
                await conn.run_sync(verify_live_database, target, database=url.database)
                await conn.exec_driver_sql(f"CREATE SCHEMA {quoted}")
                await conn.exec_driver_sql(schema_marker_sql(name, target["run_id"]))
                await conn.exec_driver_sql(f"SET LOCAL search_path TO {quoted}")
                for table in sort_tables(tables):
                    await conn.run_sync(table.create, checkfirst=False)
            try:
                yield database_checkout(target, schema=name)
            finally:
                async with engine.begin() as conn:
                    lock.assert_held()
                    await conn.run_sync(
                        verify_live_database, target, database=url.database, schema=name
                    )
                    await conn.exec_driver_sql(f"DROP SCHEMA {quoted} CASCADE")
        finally:
            await engine.dispose()
    finally:
        lock.release()


@asynccontextmanager
async def owned_table_set(engine, tables):
    """借用引擎，逐表独占创建，提交成功才登记，逆序清理以满足外键约束。"""
    created = []
    try:
        for table in tables:
            async with engine.begin() as connection:
                await connection.run_sync(table.create, checkfirst=False)
            created.append(table)
        yield
    finally:
        if created:
            async with engine.begin() as connection:
                for table in reversed(created):
                    await connection.run_sync(table.drop, checkfirst=False)


@asynccontextmanager
async def owned_tables(engine, *metadata, tables=()):
    try:
        selected = [table for group in metadata for table in group.sorted_tables]
        async with owned_table_set(engine, [*selected, *tables]):
            yield
    finally:
        await engine.dispose()


def external_database_params(dialect: str | None = None) -> list:
    targets = [
        target
        for target in TARGETS
        if target["name"] != "sqlite" and (dialect is None or target["name"] == dialect)
    ]
    if targets:
        return targets
    name = "non-sqlite" if dialect is None else dialect
    reason = f"DUSHAN_DATABASE_TEST_URLS 未提供 {name} 数据库目标"
    return [pytest.param(None, id=name, marks=pytest.mark.skip(reason=reason))]

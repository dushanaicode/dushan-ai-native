import json

import pytest
from websockets.asyncio.client import connect

from fixtures.database_fixtures import TARGETS
from framework.starter_security.definitions.constants.security_error_codes import (
    SecurityErrorCodes,
)
from framework.starter_websocket.definitions.constants.websocket_error_codes import (
    WebSocketErrorCodes,
)
from starter_websocket.conftest import ORIGIN


@pytest.mark.parametrize(
    "ws_database_target", TARGETS, ids=lambda target: target["name"], indirect=True
)
@pytest.mark.parametrize("ws_engine", ["uvicorn", "granian"], indirect=True)
async def test_per_recipient_projection_preserves_user_data_scope(socket_case):
    case = socket_case
    _, member = await case.issue(member="m2")
    _, other = await case.issue(member="m3")
    async with (
        connect(case.url(await case.ticket()), origin=ORIGIN, proxy=None) as one,
        connect(case.url(await case.ticket(member)), origin=ORIGIN, proxy=None) as two,
        connect(case.url(await case.ticket(other)), origin=ORIGIN, proxy=None) as three,
    ):
        for websocket in (one, two, three):
            await websocket.recv()
        result = await case.http.post(
            "/api/ws-test/send",
            json={
                "target": {"kind": "audience", "audience": "test"},
                "message": {
                    "type": "records",
                    "payload": {"ids": [1, 2, 3], "names": ["must-not-broadcast"]},
                },
            },
        )
        assert result.status_code == 200, result.text
        names = [
            json.loads(await websocket.recv())["payload"]["names"]
            for websocket in (one, two, three)
        ]
        assert names == [["first-member"], ["second-member"], ["third-member"]]
        await one.send('{"type":"records","payload":{"ids":[1,2,3]},"requestId":"query"}')
        response = json.loads(await one.recv())
        assert response["requestId"] == "query" and response["payload"]["names"] == ["first-member"]
        pool = (await case.http.get("/api/ws-sql/pool")).json()["pools"]["primary"]
        assert pool["leases"] == pool["checked_out"] == 0


@pytest.mark.parametrize(
    "ws_database_target", TARGETS, ids=lambda target: target["name"], indirect=True
)
async def test_sender_without_audience_send_permission_is_rejected(socket_case):
    case = socket_case
    token, _ = await case.issue(member="m2", scopes=frozenset({"read"}))
    _, other = await case.issue(member="m3")
    pool = await case.http.get("/api/ws-sql/pool", headers={"Authorization": "Bearer " + token})
    assert pool.json()["code"] == SecurityErrorCodes.DENIED.code, pool.text
    async with connect(case.url(await case.ticket(other)), origin=ORIGIN, proxy=None) as websocket:
        client_id = json.loads(await websocket.recv())["payload"]["clientId"]
        for target in (
            {"kind": "member", "member_id": "m3"},
            {"kind": "client", "client_id": client_id},
            {"kind": "audience"},
        ):
            result = await case.http.post(
                "/api/ws-sql/send-direct",
                headers={"Authorization": "Bearer " + token},
                json={
                    "target": {"audience": "test", **target},
                    "message": {"type": "echo", "payload": {"text": "unauthorized"}},
                },
            )
            assert (
                result.status_code == 200
                and result.json()["code"] == WebSocketErrorCodes.POLICY.code
            ), result.text
            assert result.json()["data"] is None
        await websocket.send('{"type":"ping"}')
        assert json.loads(await websocket.recv())["type"] == "pong"


@pytest.mark.parametrize(
    "ws_database_target", TARGETS, ids=lambda target: target["name"], indirect=True
)
async def test_sender_without_read_permission_is_judged_by_send_policy(socket_case):
    case = socket_case
    token, _ = await case.issue(member="m2", scopes=frozenset({"send"}))
    _, other = await case.issue(member="m3")
    async with connect(case.url(await case.ticket(other)), origin=ORIGIN, proxy=None) as websocket:
        await websocket.recv()
        result = await case.http.post(
            "/api/ws-sql/send-direct",
            headers={"Authorization": "Bearer " + token},
            json={
                "target": {"audience": "test", "kind": "member", "member_id": "m3"},
                "message": {"type": "echo", "payload": {"text": "send-only"}},
            },
        )
        assert result.status_code == 200 and result.json()["accepted"] == 1, result.text
        delivered = json.loads(await websocket.recv())
        assert delivered["payload"] == {"text": "send-only"} and delivered["senderId"] == "m2"


def test_missing_redis_skips_before_creating_sql_engine(tmp_path):
    """缺 Redis 时经真实 pytest 夹具依赖链直接跳过，在创建 SQL 引擎与 sqlite 文件之前停止。"""
    import inspect
    import os
    import subprocess
    import sys
    from pathlib import Path

    import starter_websocket.conftest as ws_conftest

    assert "ws_redis_port" in inspect.signature(ws_conftest.ws_sql_feature.__wrapped__).parameters

    basetemp = tmp_path / "basetemp"
    cache_dir = tmp_path / "pytest-cache"
    env = dict(os.environ, TEMP=str(tmp_path), TMP=str(tmp_path), TMPDIR=str(tmp_path))
    for name in (
        "DUSHAN_DP_REDIS_PORT",
        "DUSHAN_DATABASE_TEST_URLS",
        "DUSHAN_HTTP_REPORT",
        "PYTEST_ADDOPTS",
    ):
        env.pop(name, None)
    target = (
        f"{Path(__file__).resolve()}::test_sender_without_read_permission_is_judged_by_send_policy"
    )
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-p",
            "pytest_asyncio.plugin",
            "-o",
            f"cache_dir={cache_dir}",
            "--basetemp",
            str(basetemp),
            target,
        ],
        cwd=Path(__file__).resolve().parents[3],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "asyncio: mode=Mode.AUTO" in result.stdout, result.stdout + result.stderr
    assert "PytestConfigWarning" not in (result.stdout + result.stderr)
    assert "1 skipped" in result.stdout, result.stdout + result.stderr
    assert list(basetemp.rglob("websocket.sqlite")) == []


async def test_sql_feature_rejects_empty_external_database_url(tmp_path, module_package):
    """外部数据库目标 URL 为空时必须立刻报 ValueError，禁止回退到本地 SQLite。"""
    from fixtures.database_fixtures import load_database_targets, resolve_database_target_url
    from starter_websocket.sql_feature import sql_feature

    with pytest.raises(ValueError, match="连接地址"):
        resolve_database_target_url({"name": "mysql", "url": ""}, tmp_path / "ws.sqlite")
    with pytest.raises(ValueError, match="连接地址"):
        resolve_database_target_url({"name": "postgresql", "url": None}, tmp_path / "ws.sqlite")
    with pytest.raises(ValueError, match="非空 JSON 数组"):
        load_database_targets("[]")
    with pytest.raises(ValueError, match="缺少非空连接地址"):
        load_database_targets('[{"name": "mysql", "url": ""}]')

    with pytest.raises(ValueError, match="连接地址"):
        async with sql_feature({"name": "mysql", "url": ""}, tmp_path, module_package):
            pass
    assert not (tmp_path / "websocket.sqlite").exists()


async def test_sql_feature_disposes_engine_after_exclusive_create_failure(
    monkeypatch, tmp_path, module_package
):
    import asyncio

    import starter_websocket.sql_feature as ws_sql_feature_module

    events = []

    class FakeBegin:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def run_sync(self, fn, *, checkfirst):
            events.append((fn.__name__, checkfirst))
            raise RuntimeError("simulated create failure")

    class FakeEngine:
        def begin(self):
            return FakeBegin()

        async def dispose(self):
            events.append("dispose")

    monkeypatch.setattr(ws_sql_feature_module, "create_async_engine", lambda uri: FakeEngine())
    with pytest.raises(RuntimeError, match="simulated create failure"):
        async with (
            asyncio.timeout(10),
            ws_sql_feature_module.sql_feature(
                {"name": "sqlite", "url": None}, tmp_path, module_package
            ),
        ):
            pass
    assert events == [("create", False), "dispose"]


async def test_existing_table_is_never_reused_or_removed(monkeypatch, tmp_path, module_package):
    import asyncio
    import sqlite3
    from contextlib import closing
    from uuid import UUID

    from sqlalchemy.exc import OperationalError

    from starter_websocket import sql_feature

    monkeypatch.setattr(sql_feature, "uuid4", lambda: UUID(int=1))
    with closing(sqlite3.connect(tmp_path / "websocket.sqlite")) as db:
        db.execute("CREATE TABLE ws_records_s0000000000 (sentinel TEXT)")
        db.execute("INSERT INTO ws_records_s0000000000 VALUES ('old')")
        db.commit()
        async with asyncio.timeout(10):
            with pytest.raises(OperationalError, match="already exists"):
                async with sql_feature.sql_feature(
                    {"name": "sqlite", "url": None}, tmp_path, module_package
                ):
                    pytest.fail("旧表不得进入初始化")
        assert db.execute("SELECT sentinel FROM ws_records_s0000000000").fetchall() == [("old",)]


def test_external_database_requires_ownership_before_use():
    from fixtures.database_fixtures import load_database_targets

    with pytest.raises(ValueError, match="run_id"):
        load_database_targets('[{"name":"mysql","url":"mysql+aiomysql://localhost/example"}]')


async def test_partial_create_only_cleans_committed_tables(tmp_path):
    import asyncio
    import sqlite3
    from contextlib import closing

    from sqlalchemy import Column, Integer, MetaData, Table
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.ext.asyncio import create_async_engine

    from fixtures.database_fixtures import owned_tables

    path = tmp_path / "partial.sqlite"
    metadata = MetaData()
    for name in ("first", "old"):
        Table(name, metadata, Column("id", Integer, primary_key=True))
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE old (id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO old VALUES (7)")
        db.commit()
        engine = create_async_engine(f"sqlite+aiosqlite:///{path.as_posix()}")
        with pytest.raises(OperationalError, match="already exists"):
            async with asyncio.timeout(10), owned_tables(engine, metadata):
                pytest.fail("不得复用旧表")
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [
            ("old",)
        ]
        assert db.execute("SELECT id FROM old").fetchall() == [(7,)]


@pytest.mark.parametrize("mismatch", ["instance", "run", "database"])
async def test_checkout_rejects_switched_target_before_drop(monkeypatch, tmp_path, mismatch):
    import asyncio
    import sqlite3
    from contextlib import closing

    from sqlalchemy import Column, Integer, MetaData, Table, event
    from sqlalchemy.ext.asyncio import create_async_engine

    from fixtures import database_fixtures
    from fixtures.resource_ownership import ResourceOwnershipError

    path = tmp_path / "checked.sqlite"
    uri = f"sqlite+aiosqlite:///{path.as_posix()}"
    target = {
        "name": "mysql",
        "url": uri,
        "run_id": "run_example",
        "instance_id": "instance-a",
    }
    monkeypatch.setattr(database_fixtures, "TARGETS", [{"name": "sqlite", "url": None}, target])
    engine = create_async_engine(uri)
    events = []
    for operation in ("checkout", "checkin"):
        event.listen(engine.sync_engine, operation, lambda *_, op=operation: events.append(op))
    event.listen(
        engine.sync_engine,
        "engine_connect",
        database_fixtures._verify_external_connection,
    )
    metadata = MetaData()
    Table("created_here", metadata, Column("id", Integer, primary_key=True))
    switched = False

    @event.listens_for(engine.sync_engine, "before_cursor_execute", retval=True)
    def identity(conn, cursor, statement, parameters, context, executemany):
        if statement == "SELECT @@server_uuid, DATABASE()":
            host = "instance-b" if switched and mismatch == "instance" else "instance-a"
            db = "other" if switched and mismatch == "database" else engine.url.database
            return "SELECT ?, ?", (host, db)
        if "FROM dushan_test_run" in statement:
            run = "other_run" if switched and mismatch == "run" else "run_example"
            return "SELECT ?, ?", (run, "instance-a")
        return statement, parameters

    with pytest.raises(ResourceOwnershipError):
        async with (
            asyncio.timeout(10),
            database_fixtures.owned_tables(engine, metadata),
        ):
            switched = True
    assert events == ["checkout", "checkin", "checkout", "checkin"]
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT id FROM created_here").fetchall() == []

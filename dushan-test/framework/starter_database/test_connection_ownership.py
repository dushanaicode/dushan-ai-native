import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import Column, Integer, MetaData, Table, create_engine, event, inspect
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures import database_fixtures as databases
from fixtures.resource_ownership import ResourceOwnershipError, database_marker_sql
from framework.starter_database.connection.connection_factory import ConnectionFactory


def _mysql_target():
    return {
        "name": "mysql",
        "url": "mysql+aiomysql://localhost/owned",
        "instance_id": "instance-a",
        "run_id": "run_example",
    }


def _simulate_mysql(engine, target):
    live = dict(
        instance=target["instance_id"], run=target["run_id"], database="owned", writes=[], checks=0
    )
    stamp = database_marker_sql("owned", "mysql", target["run_id"]).split("'")[1]
    live["stamp"] = stamp

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def respond(conn, cur, statement, params, ctx, many):
        if statement.startswith("SELECT @@server_uuid"):
            live["checks"] += 1
            return "SELECT ?, ?", (live["instance"], live["database"])
        if "dushan_test_run" in statement:
            return "SELECT ?, ?", (live["run"], live["instance"])
        if "dushan_test_owner" in statement:
            return "SELECT ?", (live["stamp"],)
        if statement.lstrip().startswith(("CREATE", "INSERT", "DROP")):
            live["writes"].append(statement.split()[0])
        return statement, params

    return live


@pytest.mark.parametrize("field", ["instance", "run", "database", "stamp"])
def test_owned_mysql_ddl_refuses_wrong_destination_even_on_first_checkout(monkeypatch, field):
    engine = create_engine("sqlite://")
    target = _mysql_target()
    live = _simulate_mysql(engine, target)
    resources = {
        "mysql_server_uuid": target["instance_id"],
        "run_id": target["run_id"],
        "mysql_port": 3306,
    }
    monkeypatch.setattr(databases, "create_engine", lambda url: engine)
    managed = databases.owned_mysql_engine(resources, "owned")
    live[field] = "another"
    try:
        with pytest.raises(ResourceOwnershipError), managed.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE refused(id int)")
        assert live["writes"] == []
    finally:
        managed.dispose()


@pytest.mark.parametrize("field", ["instance", "run", "database"])
@pytest.mark.parametrize("overlap", [False, True])
async def test_application_rechecks_the_same_pool_before_business_writes(
    monkeypatch, field, overlap
):
    target = _mysql_target()
    engine = create_async_engine("sqlite+aiosqlite://")
    live = _simulate_mysql(engine.sync_engine, target)
    monkeypatch.setattr(ConnectionFactory, "create", staticmethod(lambda source, settings: engine))
    if overlap:
        # 同一数据库还出现在框架清单时，受管引擎仍只执行自己的核验。
        overlapping = {**target, "url": str(engine.url.set(database="owned"))}
        engine.sync_engine.url = engine.url.set(database="owned")
        monkeypatch.setattr(databases, "TARGETS", [{"name": "sqlite", "url": None}, overlapping])
        event.listen(engine.sync_engine, "engine_connect", databases._verify_external_connection)

    @asynccontextmanager
    async def lifespan():
        primary = ConnectionFactory.create(SimpleNamespace(role="primary"), None)
        async with primary.begin() as conn:
            await conn.exec_driver_sql("CREATE TABLE fresh(id int)")
        yield primary

    try:
        async with (
            asyncio.timeout(10),
            databases.verified_lifespan(lifespan(), databases.database_checkout(target)) as primary,
        ):
            live[field] = "another"
            with pytest.raises(ResourceOwnershipError):
                async with primary.begin() as conn:
                    await conn.exec_driver_sql("INSERT INTO fresh VALUES (1)")
            assert live["writes"] == ["CREATE"]
            assert live["checks"] == 2
    finally:
        await asyncio.wait_for(engine.dispose(), timeout=5)


@pytest.mark.parametrize("scenario", ["foreign", "missing_run", "switched", "taken_over", "ok"])
async def test_postgres_schema_checks_creation_and_cleanup_connections(monkeypatch, scenario):
    engine = create_async_engine("sqlite+aiosqlite://")
    monkeypatch.setattr(databases, "create_async_engine", lambda url: engine)
    target = {
        **_mysql_target(),
        "name": "postgresql",
        "url": "postgresql+asyncpg://localhost/owned",
    }
    lock = SimpleNamespace(acquire=lambda: None, release=lambda: None, assert_held=lambda: None)
    writes = []
    instance = "another" if scenario == "foreign" else target["instance_id"]
    stamp = None

    @event.listens_for(engine.sync_engine, "before_cursor_execute", retval=True)
    def respond(conn, cur, statement, params, ctx, many):
        nonlocal stamp
        if "pg_control_system()" in statement:
            return "SELECT ?, ?", (instance, "owned")
        if "dushan_test_run" in statement:
            if scenario == "missing_run":
                return "SELECT 1, 1 WHERE 0", ()
            return "SELECT ?, ?", (target["run_id"], target["instance_id"])
        if "pg_namespace" in statement:
            return "SELECT ?", (stamp,)
        if statement.startswith("COMMENT ON SCHEMA"):
            stamp = statement.split("'")[1]
        if statement.startswith(("CREATE SCHEMA", "COMMENT ON SCHEMA", "DROP SCHEMA")):
            writes.append(statement.split()[0])
        if "SCHEMA" in statement or "search_path" in statement:
            return "SELECT 1", ()
        return statement, params

    async def use_schema():
        nonlocal instance, stamp
        async with databases.owned_postgres_schema(target, lock, "owned_schema", []) as checkout:
            assert stamp
            async with engine.connect() as conn:
                await conn.run_sync(checkout)
            if scenario == "switched":
                instance = "another"
            if scenario == "taken_over":
                stamp = "replaced"

    async with asyncio.timeout(10):
        if scenario == "ok":
            await use_schema()
            assert writes == ["CREATE", "COMMENT", "DROP"]
        else:
            with pytest.raises(ResourceOwnershipError):
                await use_schema()
            assert writes == (
                [] if scenario in {"foreign", "missing_run"} else ["CREATE", "COMMENT"]
            )


@pytest.mark.parametrize("collision", [0, 1, None])
async def test_table_subset_never_changes_old_tables_after_setup_failure(tmp_path, collision):
    path = tmp_path / "owned.sqlite"
    async_engine = create_async_engine(f"sqlite+aiosqlite:///{path.as_posix()}")
    sync_engine = create_engine(f"sqlite:///{path.as_posix()}")
    metadata = MetaData()
    tables = [
        Table(name, metadata, Column("id", Integer, primary_key=True))
        for name in ("first_table", "second_table")
    ]
    Table("unmanaged", metadata, Column("id", Integer, primary_key=True))
    try:
        if collision is not None:
            original = tables[collision]
            with sync_engine.begin() as conn:
                original.create(conn)
                conn.execute(original.insert(), {"id": 42})
        async with asyncio.timeout(10):
            if collision is None:
                with pytest.raises(IntegrityError):
                    async with databases.owned_tables(async_engine, tables=tables):
                        assert sorted(inspect(sync_engine).get_table_names()) == [
                            "first_table",
                            "second_table",
                        ]
                        async with async_engine.begin() as conn:
                            await conn.execute(tables[0].insert(), [{"id": 1}, {"id": 1}])
                assert inspect(sync_engine).get_table_names() == []
            else:
                with pytest.raises(OperationalError, match="already exists"):
                    async with databases.owned_tables(async_engine, tables=tables):
                        pytest.fail("复用了现有表")
                assert inspect(sync_engine).get_table_names() == [original.name]
                with sync_engine.connect() as conn:
                    assert conn.execute(original.select()).all() == [(42,)]
    finally:
        sync_engine.dispose()


@pytest.mark.parametrize("field", ["instance", "run", "database"])
async def test_reconnected_cleanup_stops_before_any_table_drop(field):
    target = _mysql_target()
    engine = create_async_engine("sqlite+aiosqlite://")
    live = _simulate_mysql(engine.sync_engine, target)
    databases.bind_database_engine(engine.sync_engine, databases.database_checkout(target))
    metadata = MetaData()
    Table("fresh", metadata, Column("id", Integer, primary_key=True))
    with pytest.raises(ResourceOwnershipError):
        async with asyncio.timeout(10), databases.owned_tables(engine, metadata):
            live[field] = "another"
    assert live["writes"] == ["CREATE"]


async def test_application_startup_binds_only_its_own_primary(monkeypatch):
    target = _mysql_target()
    primary, replica, unrelated = [create_async_engine("sqlite+aiosqlite://") for _ in range(3)]
    live = _simulate_mysql(primary.sync_engine, target)
    live["instance"] = "switched"
    monkeypatch.setattr(ConnectionFactory, "create", staticmethod(lambda source, engine: engine))

    async def open_pool(role, engine):
        pool = ConnectionFactory.create(SimpleNamespace(role=role), engine)
        async with pool.begin() as connection:
            await connection.exec_driver_sql("CREATE TABLE local_data(id int)")

    @asynccontextmanager
    async def lifespan():
        await open_pool("replica", replica)
        other = await asyncio.to_thread(
            ConnectionFactory.create, SimpleNamespace(role="primary"), unrelated
        )
        async with other.connect() as connection:
            await connection.exec_driver_sql("SELECT 1")
        await asyncio.create_task(open_pool("primary", unrelated))
        await open_pool("primary", primary)
        yield

    try:
        async with asyncio.timeout(10):
            with pytest.raises(ResourceOwnershipError, match="实际数据库实例或当前库与清单不一致"):
                async with databases.verified_lifespan(
                    lifespan(), databases.database_checkout(target)
                ):
                    pytest.fail("主库未核验")
            assert live["checks"] == 1
            assert not live["writes"]
    finally:
        async with asyncio.timeout(5):
            for engine in (primary, replica, unrelated):
                await engine.dispose()

import asyncio
import hashlib
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
import yaml
from sqlalchemy import delete, event, insert, select
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.database_fixtures import (
    bind_application_database,
    bind_database_engine,
    owned_mysql_checkout,
)
from fixtures.resource_ownership import ResourceOwnershipError
from framework.starter_database.connection.connection_factory import ConnectionFactory
from framework.starter_database.public import SessionProvider
from framework.starter_job.public import JobContext, JobTriggerKind
from framework.starter_mq.core.message_codec import MessageCodec
from framework.starter_mq.jobs.outbox_job import OutboxJob
from framework.starter_mq.model.outbox_job_parameters import OutboxJobParameters
from framework.starter_mq.public import (
    MessageEnvelope,
    MessageMode,
    OutboxProvider,
    PreparedMessage,
)
from framework.starter_security.public import SecurityErrorCodes, SecurityException
from module_infra.dal.dataobject.mq.mq_outbox_do import MqOutboxDO
from module_infra.spi.mq.outbox_provider_adapter import OutboxProviderAdapter
from server.starter_server import StarterServer

pytestmark = pytest.mark.asyncio(loop_scope="module")


async def test_real_host_outbox_job_requires_dispatch_capability_and_cleans_once(
    infra_app, infra_database, tmp_path_factory
):
    """真实宿主拒绝不匹配的能力，单次补扫清理到期终态记录。"""
    values = yaml.safe_load(
        (infra_app.state.bootstrap.base_dir / "application.yaml").read_text(encoding="utf-8")
    )
    suffix = uuid4().hex
    for name in ("job", "mq", "websocket"):
        values["config"]["models"][name]["namespace"] = "outbox-host-" + suffix
    values["config"]["models"]["database"]["snowflake_machine_id"] = 924
    folder = tmp_path_factory.mktemp("outbox-host-config")
    (folder / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    app = StarterServer.create_app(
        base_dir=folder, app_env="dev", environ={"MQ_OUTBOX_ENABLED": "true"}
    )
    resources, database_name, _ = infra_database
    checkout = owned_mysql_checkout(resources, database_name)
    bind_application_database(app, checkout)
    record_id = hashlib.sha256(MessageCodec.canonical(["events", suffix])).hexdigest()
    now = datetime.now(UTC)
    retired = now - timedelta(days=8)
    audit = dict(create_time=now.replace(tzinfo=None), update_time=now.replace(tzinfo=None))
    engine = create_async_engine(
        f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{database_name}?charset=utf8mb4"
    )
    async with AsyncExitStack() as cleanup:
        cleanup.push_async_callback(engine.dispose)
        bind_database_engine(engine.sync_engine, checkout)
        async with engine.begin() as connection:
            message = PreparedMessage(
                mode=MessageMode.STREAM,
                envelope=MessageEnvelope(
                    version=1,
                    message_id=suffix,
                    destination="events",
                    authority="session",
                    capability=None,
                    proof="dGVzdA==",
                    payload="dGVzdA==",
                    issued_at=retired.timestamp(),
                    expires_at=retired.timestamp() + 3600,
                    attempt=0,
                    ready_at=retired.timestamp(),
                    consumer_key=None,
                    trace_headers={},
                    signature="0" * 64,
                ),
            )
            inserted = await connection.execute(
                insert(MqOutboxDO).values(
                    record_id=record_id,
                    message=message.model_dump_json(),
                    state="cancelled",
                    attempts=0,
                    created_at_us=app.state.bootstrap.date_utils.to_timestamp_micros(retired),
                    ready_at_us=app.state.bootstrap.date_utils.to_timestamp_micros(retired),
                    finished_at_us=app.state.bootstrap.date_utils.to_timestamp_micros(retired),
                    **audit,
                )
            )
            inserted_id = inserted.inserted_primary_key[0]

        async def delete_inserted():
            async with engine.begin() as connection:
                await connection.execute(
                    delete(MqOutboxDO).where(
                        MqOutboxDO.id == inserted_id, MqOutboxDO.record_id == record_id
                    )
                )

        # 只有插入事务成功提交后才登记本行的清理。
        cleanup.push_async_callback(delete_inserted)
        async with app.router.lifespan_context(app):
            with app.state.application_context.execution():
                container = app.state.application_context.container
                provider = container.get(OutboxProvider)
                assert isinstance(provider, OutboxProviderAdapter)
                assert app.state.mq.outbox is provider
                job = container.get(OutboxJob)
                database = container.get(SessionProvider)

            async def dispatch():
                async with database.read_session(force_primary=True) as session:
                    rows = (
                        await session.scalars(
                            select(MqOutboxDO.state).where(MqOutboxDO.record_id == record_id)
                        )
                    ).all()
                assert rows == ["cancelled"]
                context = JobContext(
                    job_id="1",
                    handler_key=OutboxJob.__job__.key,
                    request_id=suffix,
                    attempt=1,
                    trigger=JobTriggerKind.MANUAL,
                    scheduled_at=now,
                )
                return await job.execute(OutboxJobParameters(), context)

            with pytest.raises(SecurityException) as error:
                await app.state.security.run_workload(
                    "mq.outbox", dispatch, capability="infra.log.write"
                )
            assert error.value.error_code is SecurityErrorCodes.DENIED
            result = await app.state.security.run_workload(
                "mq.outbox", dispatch, capability="mq.outbox.dispatch"
            )
            assert result["cleaned"] == 1
            assert sum(value for key, value in result.items() if key != "cleaned") == 0
            async with engine.connect() as connection:
                assert (
                    await connection.scalar(
                        select(MqOutboxDO.id).where(MqOutboxDO.record_id == record_id)
                    )
                    is None
                )


@pytest.mark.parametrize(
    ("fault", "error", "message", "writes"),
    [
        ("owner", ResourceOwnershipError, "待操作数据库不属于本次运行", []),
        ("insert", RuntimeError, "insert failed", ["INSERT"]),
        ("commit", RuntimeError, "commit failed", ["INSERT"]),
        ("host", ResourceOwnershipError, "无法核实数据库实例或运行标记", ["INSERT", "DELETE"]),
        ("switch", ResourceOwnershipError, "实际数据库实例或当前库与清单不一致", ["INSERT"]),
        ("cleanup", RuntimeError, "delete failed", ["INSERT", "DELETE"]),
        ("replacement", RuntimeError, "host stopped", ["INSERT", "DELETE"]),
    ],
    ids=["owner", "insert", "commit", "host", "switch", "cleanup", "replacement"],
)
async def test_host_checks_each_pool_and_only_cleans_its_committed_row(
    fault, error, message, writes, monkeypatch, tmp_path_factory, config_dir, mysql_pool_stub
):
    storage, primary = mysql_pool_stub(), mysql_pool_stub()
    resources = dict(mysql_port=3306, mysql_server_uuid="local", run_id="run_test")
    async with asyncio.timeout(5), storage.engine.begin() as connection:
        await connection.run_sync(MqOutboxDO.__table__.create)
    storage.operations.clear()
    if fault == "owner":
        storage.stamp = "reused"
    if fault == "host":
        primary.run = None
    deleted = []

    @event.listens_for(storage.engine.sync_engine, "before_cursor_execute")
    def fail_write(conn, cursor, statement, params, context, many):
        if fault == "insert" and statement.startswith("INSERT"):
            raise RuntimeError("insert failed")
        if fault == "cleanup" and statement.startswith("DELETE"):
            raise RuntimeError("delete failed")

    @event.listens_for(storage.engine.sync_engine, "commit")
    def fail_commit(conn):
        if fault == "commit":
            raise RuntimeError("commit failed")

    @event.listens_for(storage.engine.sync_engine, "after_cursor_execute")
    def record_delete(conn, cursor, statement, params, context, many):
        if statement.startswith("DELETE"):
            deleted.append(cursor.rowcount)

    @asynccontextmanager
    async def startup(app):
        engine = ConnectionFactory.create(SimpleNamespace(role="primary"), None)
        async with engine.begin() as connection:
            await connection.exec_driver_sql("CREATE TABLE job(id int)")
        if fault == "switch":
            storage.instance = "another"
        if fault == "replacement":
            async with storage.engine.begin() as connection:
                await connection.execute(MqOutboxDO.__table__.update().values(id=99))
        yield

    def stop():
        raise RuntimeError("host stopped")

    bootstrap = SimpleNamespace(
        base_dir=config_dir(), date_utils=SimpleNamespace(to_timestamp_micros=lambda value: 1)
    )
    app = SimpleNamespace(
        state=SimpleNamespace(
            bootstrap=bootstrap, application_context=SimpleNamespace(execution=stop)
        ),
        router=SimpleNamespace(lifespan_context=startup),
    )
    monkeypatch.setattr(StarterServer, "create_app", lambda **kw: app)
    monkeypatch.setattr(sys.modules[__name__], "create_async_engine", lambda url: storage.engine)
    monkeypatch.setattr(
        ConnectionFactory, "create", staticmethod(lambda source, settings: primary.engine)
    )
    try:
        async with asyncio.timeout(10):
            with pytest.raises(error, match=message):
                await test_real_host_outbox_job_requires_dispatch_capability_and_cleans_once(
                    app, (resources, "owned", None), tmp_path_factory
                )
        assert storage.disposed == 1
        assert [op for op in storage.operations if op in {"INSERT", "DELETE"}] == writes
        if fault == "host":
            assert primary.operations == ["instance", "run"]
            assert deleted == [1]
        if fault == "switch":
            assert storage.operations[-1] == "instance"
        if fault == "replacement":
            assert deleted == [0]
        assert storage.operations[:3] == ["instance", "run", "owner"]
    finally:
        await asyncio.wait_for(primary.engine.dispose(), timeout=5)
        if not storage.disposed:
            await asyncio.wait_for(storage.engine.dispose(), timeout=5)

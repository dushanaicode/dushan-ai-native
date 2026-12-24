import asyncio
import base64
import hashlib
import json
import os
import sys
import time
from contextlib import AsyncExitStack, aclosing, contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import bind_database_engine, owned_mysql_checkout, verified_lifespan
from fixtures.resource_ownership import ResourceOwnershipError, owned_mysql_database
from framework.common.dates import DateTimeOptions, DateUtils
from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_config.provider.config_provider import ConfigProvider
from framework.starter_database.connection.connection_factory import ConnectionFactory
from framework.starter_database.public import DatabaseSettings, SessionProvider
from framework.starter_di.config.di_settings import DiSettings
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_di.core.di_container import DiContainer
from framework.starter_mq.core.consumer_runner import ConsumerRunner
from framework.starter_mq.core.message_codec import MessageCodec
from framework.starter_mq.public import (
    MessageEnvelope,
    MessageMode,
    MQErrorCodes,
    MQException,
    MQService,
    OutboxRecord,
    OutboxService,
    OutboxState,
    PreparedMessage,
    PublishReceipt,
)
from module_infra.dal.dataobject.job.job_signal_do import JobSignalDO
from module_infra.dal.dataobject.mq.mq_outbox_do import MqOutboxDO
from module_infra.dal.mapper.mq.mq_outbox_mapper import MqOutboxMapper
from module_infra.spi.mq.outbox_provider_adapter import OutboxProviderAdapter


class OutboxCase:
    def __init__(self, application, database, store, engine):
        self.application, self.database, self.store, self.engine = (
            application,
            database,
            store,
            engine,
        )
        self.settings = SimpleNamespace(
            signing_secret=SecretStr("outbox-persistence-test-secret"),
            max_message_bytes=1_000_000,
            max_proof_bytes=65536,
            clock_skew_seconds=5,
            max_age_seconds=3600,
            outbox_enabled=True,
            outbox_batch_size=10,
            outbox_lease_seconds=30,
            outbox_max_attempts=3,
            outbox_retry_seconds=1,
            max_retry_delay_seconds=10,
            command_timeout_seconds=2,
            renew_seconds=1,
        )
        self.codec = MessageCodec(self.settings)

    @contextmanager
    def enter(self):
        with self.application.execution(), self.database.scope():
            yield

    def record(self, *, attempts=0, payload=b"payload"):
        now = datetime.now(UTC)
        issued = int(time.time()) - 1 + 0.4418597
        envelope = self.codec.sign(
            MessageEnvelope(
                version=1,
                message_id=uuid4().hex,
                destination="events",
                authority="session",
                capability=None,
                proof=base64.b64encode(b"proof").decode(),
                payload=base64.b64encode(payload).decode(),
                issued_at=issued,
                expires_at=issued + 3600,
                attempt=0,
                ready_at=issued,
                consumer_key=None,
                trace_headers={},
                signature="0" * 64,
            )
        )
        return OutboxRecord(
            id=hashlib.sha256(
                self.codec.canonical([envelope.destination, envelope.message_id])
            ).hexdigest(),
            message=PreparedMessage(mode=MessageMode.STREAM, envelope=envelope),
            state=OutboxState.PENDING,
            attempts=attempts,
            created_at=now,
            ready_at=now,
            claim_token=None,
            claim_expires_at=None,
            finished_at=None,
            error_type=None,
        )

    async def claim(self, record_id=None, *, now=None, max_attempts=3):
        return await self.store.claim(
            now=now or datetime.now(UTC),
            lease_seconds=30,
            max_attempts=max_attempts,
            record_id=record_id,
        )

    async def rows(self):
        async with self.database.read_session(force_primary=True) as session:
            return list((await session.scalars(select(MqOutboxDO).order_by(MqOutboxDO.id))).all())


@pytest.fixture(params=["sqlite", "mysql"])
async def outbox_case(request, tmp_path, config_dir):
    async with AsyncExitStack() as resource_stack:
        if request.param == "mysql":
            if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
                pytest.skip("需要固定 MySQL 测试资源清单")
            resources, name, _ = resource_stack.enter_context(
                owned_mysql_database(
                    resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
                    default_prefix="outbox_test_",
                    purpose="mq_outbox_persistence",
                    include_redis_db=None,
                    open_work_connection=False,
                )
            )
            checkout = owned_mysql_checkout(resources, name)
            mysql_port = resources["mysql_port"]
            url = f"mysql+aiomysql://root@127.0.0.1:{mysql_port}/{name}?charset=utf8mb4"
        else:
            checkout = None
            url = f"sqlite+aiosqlite:///{(tmp_path / 'outbox.sqlite').as_posix()}"
        engine = create_async_engine(url)
        resource_stack.push_async_callback(engine.dispose)
        bind_database_engine(engine.sync_engine, checkout)
        expected_dialect = "mysql" if request.param == "mysql" else "sqlite"
        assert engine.dialect.name == expected_dialect, (request.param, engine.dialect.name)
        configuration = ConfigProvider(BootstrapConfigProvider.load(config_dir(), environ={}), [])
        resource_stack.callback(configuration.close)
        application = ApplicationContext(
            DiContainer(
                (),
                configuration=configuration,
                settings=ConfigFactory.build(DiSettings, "di"),
                enabled_modules=frozenset(),
            )
        )
        settings = ConfigFactory.values()["config"]["models"]["database"]
        settings.update(
            enabled=True,
            health_check_enabled=False,
            sources=[
                dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
            ],
        )
        database = SessionProvider(DatabaseSettings.model_validate(settings))
        mapper = MqOutboxMapper()
        mapper.session_provider = database
        store = OutboxProviderAdapter()
        store.database, store.mapper = database, mapper
        store.date_utils = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime"))
        resource_stack.push_async_callback(application.shutdown)
        async with engine.begin() as connection:
            for model in (MqOutboxDO, JobSignalDO):
                await connection.run_sync(model.__table__.create)
        await application.startup()
        application.mark_ready()
        async with verified_lifespan(database.lifespan(), checkout):
            yield OutboxCase(application, database, store, engine)


async def test_insert_shares_business_transaction_and_rejects_content_conflict(outbox_case):
    case = outbox_case
    record = case.record()
    with case.enter():
        with pytest.raises(ValueError, match="rollback"):
            async with case.database.transaction() as session:
                await session.execute(insert(JobSignalDO).values(id=1, revision=1))
                await case.store.insert(record)
                raise ValueError("rollback")
        assert await case.rows() == []
        async with case.database.read_session() as session:
            assert await session.scalar(select(func.count()).select_from(JobSignalDO)) == 0
        async with case.database.transaction() as session:
            await session.execute(insert(JobSignalDO).values(id=1, revision=1))
            await case.store.insert(record)
        async with case.database.read_session() as session:
            assert (
                await session.scalar(select(JobSignalDO.revision).where(JobSignalDO.id == 1)) == 1
            )
        await case.store.insert(record)
        assert len(await case.rows()) == 1
        with pytest.raises(MQException) as error:
            changed = record.message.envelope.model_copy(update={"payload": "b3RoZXI="})
            message = record.message.model_copy(update={"envelope": case.codec.sign(changed)})
            await case.store.insert(record.model_copy(update={"message": message}))
        assert error.value.error_code is MQErrorCodes.CONFLICT
        assert (await case.rows())[0].message == record.message.model_dump_json()


async def test_claim_is_exclusive_and_independently_committed(outbox_case, monkeypatch):
    case = outbox_case
    record = case.record()
    with case.enter():
        await case.store.insert(record)

    async def claim():
        with case.enter():
            return await case.claim(record.id)

    barrier = asyncio.Barrier(2)
    select_ready = case.store.mapper.select_ready

    async def select_same_candidate(*args):
        row = await select_ready(*args)
        assert row is not None and row.record_id == record.id
        await barrier.wait()
        return row

    with monkeypatch.context() as patch:
        patch.setattr(case.store.mapper, "select_ready", select_same_candidate)
        claims = await asyncio.wait_for(asyncio.gather(claim(), claim()), timeout=10)
    assert sum(value is not None for value in claims) == 1
    claimed = next(value for value in claims if value is not None)
    assert claimed.attempts == 1 and len(claimed.claim_token) == 32
    with case.enter():
        row = (await case.rows())[0]
        assert row.state == "sending" and row.attempts == claimed.attempts
        assert row.claim_token == claimed.claim_token
        assert row.claim_expires_at_us == case.store.date_utils.to_timestamp_micros(
            claimed.claim_expires_at
        )
        another = case.record()
        await case.store.insert(another)
        with pytest.raises(ValueError, match="outer"):
            async with case.database.transaction():
                await case.claim(another.id)
                raise ValueError("outer")
        assert all(row.state == "sending" for row in await case.rows())


@pytest.mark.parametrize(
    "changed_field, expected_attempts",
    [
        ("state", 0),
        ("ready_at_us", 0),
        ("attempts", 1),
        ("attempts", 3),
        ("claim_token", 0),
        ("claim_expires_at_us", 0),
    ],
)
async def test_claim_rechecks_candidate_before_update(
    outbox_case, monkeypatch, changed_field, expected_attempts
):
    """候选读取后条件已变化，不能凭旧快照领取或覆盖现有租约。"""
    case = outbox_case
    now = datetime.now(UTC)
    changes = {
        "state": OutboxState.CANCELLED.value,
        "ready_at_us": case.store.date_utils.to_timestamp_micros(now + timedelta(seconds=1)),
        "attempts": expected_attempts,
        "claim_token": uuid4().hex,
        "claim_expires_at_us": case.store.date_utils.to_timestamp_micros(
            now + timedelta(seconds=30)
        ),
    }
    select_ready = case.store.mapper.select_ready

    async def change_candidate(*args):
        row = await select_ready(*args)
        assert row is not None
        async with case.database.transaction(propagation="requires_new"):
            await case.store.mapper.write(
                update(MqOutboxDO)
                .where(MqOutboxDO.id == row.id)
                .values({changed_field: changes[changed_field]})
            )
        assert row.state == "pending" and row.attempts == 0
        return row

    with case.enter():
        record = case.record()
        await case.store.insert(record)
        monkeypatch.setattr(case.store.mapper, "select_ready", change_candidate)
        assert await case.claim(record.id, now=record.ready_at) is None
        row = (await case.rows())[0]
        assert getattr(row, changed_field) == changes[changed_field]
        assert row.state == (changes["state"] if changed_field == "state" else "pending")
        assert row.attempts == expected_attempts
        assert row.claim_token == (
            changes["claim_token"] if changed_field == "claim_token" else None
        )


async def test_concurrent_same_record_insert_is_idempotent(outbox_case):
    case = outbox_case
    record = case.record()

    async def save():
        with case.enter():
            await case.store.insert(record)

    await asyncio.gather(save(), save())
    with case.enter():
        assert len(await case.rows()) == 1
        assert (await case.rows())[0].message == record.message.model_dump_json()


async def test_claim_rejects_exhausted_record_missed_by_expiry_scan(outbox_case, monkeypatch):
    """过期扫描与重试结算并发时，即使扫描未见候选，也不能超次数认领。"""
    case = outbox_case
    with case.enter():
        record = case.record(attempts=3)
        await case.store.insert(record)
        monkeypatch.setattr(case.store.mapper, "expire", AsyncMock())
        assert await case.claim(record.id, max_attempts=3) is None
        row = (await case.rows())[0]
        assert row.state == "pending" and row.attempts == 3 and row.claim_token is None


@pytest.mark.parametrize("by_id", [False, True])
async def test_claim_skips_exhausted_and_expired_messages(outbox_case, by_id):
    """按编号和批量扫描均只领取就绪消息，过期的发送不重放。"""
    case = outbox_case
    with case.enter():
        ready = case.record()
        exhausted = case.record(attempts=3)
        expired = case.record(attempts=1).model_copy(
            update={
                "state": OutboxState.SENDING,
                "claim_token": uuid4().hex,
                "claim_expires_at": datetime.now(UTC) - timedelta(microseconds=1),
            }
        )
        for record in (exhausted, expired, ready):
            await case.store.insert(record)
        claimed = await case.claim(ready.id if by_id else None)
        assert claimed is not None and claimed.message == ready.message
        assert claimed.attempts == 1
        rows = {row.record_id: row for row in await case.rows()}
        assert rows[ready.id].state == "sending"
        assert rows[ready.id].claim_token == claimed.claim_token
        assert rows[exhausted.id].state == "dead"
        assert rows[expired.id].state == "unknown"
        assert rows[expired.id].claim_token is None
        assert rows[expired.id].claim_expires_at_us is None
        assert await case.claim() is None


async def test_retry_replaces_token_and_expired_live_state_cannot_finish(outbox_case):
    case = outbox_case
    with case.enter():
        record = case.record()
        await case.store.insert(record)
        original = await case.claim(record.id)
        await case.store.finish(
            original,
            state=OutboxState.PENDING,
            ready_at=datetime.now(UTC),
            error_type="ConfirmationError",
            receipt=None,
        )
        retried = await case.claim(record.id)
        assert retried.claim_token != original.claim_token and retried.attempts == 2
        assert retried.message == original.message
        receipt = PublishReceipt(record.message.envelope.message_id, "stream_entry", "1-0")
        with pytest.raises(MQException) as stale:
            await case.store.finish(
                original,
                state=OutboxState.PUBLISHED,
                ready_at=datetime.now(UTC),
                error_type=None,
                receipt=receipt,
            )
        assert stale.value.error_code is MQErrorCodes.LEASE
        await case.store.mapper.write(
            update(MqOutboxDO)
            .where(MqOutboxDO.record_id == record.id)
            .values(
                claim_expires_at_us=case.store.date_utils.to_timestamp_micros(
                    datetime.now(UTC) - timedelta(microseconds=1)
                )
            )
        )
        with pytest.raises(MQException) as expired:
            await case.store.finish(
                retried,
                state=OutboxState.PUBLISHED,
                ready_at=datetime.now(UTC),
                error_type=None,
                receipt=receipt,
            )
        assert expired.value.error_code is MQErrorCodes.LEASE
        assert (await case.rows())[0].state == "sending"


async def test_microsecond_boundaries_and_expired_sending_never_replay(outbox_case):
    case = outbox_case
    now = datetime.now(UTC).replace(microsecond=654321)
    record = case.record().model_copy(update={"created_at": now, "ready_at": now})
    with case.enter():
        await case.store.insert(record)
        assert await case.claim(record.id, now=now - timedelta(microseconds=1)) is None
        claimed = await case.claim(record.id, now=now)
        assert claimed.created_at == now
        assert claimed.ready_at == now
        assert claimed.claim_expires_at == now + timedelta(seconds=30)
        assert await case.claim(record.id, now=claimed.claim_expires_at) is None
        row = (await case.rows())[0]
        assert row.state == "unknown" and row.attempts == 1
        with pytest.raises(MQException) as error:
            await case.store.finish(
                claimed,
                state=OutboxState.PUBLISHED,
                ready_at=now,
                error_type=None,
                receipt=PublishReceipt(claimed.message.envelope.message_id, "stream_entry", "1-0"),
            )
        assert error.value.error_code is MQErrorCodes.LEASE
        assert await case.store.cleanup(before=now + timedelta(days=1), limit=10) == 0


async def test_finish_requires_live_token_and_same_success_receipt_is_idempotent(outbox_case):
    case = outbox_case
    with case.enter():
        record = case.record()
        await case.store.insert(record)
        claimed = await case.claim(record.id)
        receipt = PublishReceipt(record.message.envelope.message_id, "stream_entry", "1-0")
        for invalid in (claimed.model_copy(update={"claim_token": uuid4().hex}),):
            with pytest.raises(MQException) as error:
                await case.store.finish(
                    invalid,
                    state=OutboxState.PUBLISHED,
                    ready_at=datetime.now(UTC),
                    error_type=None,
                    receipt=receipt,
                )
            assert error.value.error_code is MQErrorCodes.LEASE
        for _ in range(2):
            await case.store.finish(
                claimed,
                state=OutboxState.PUBLISHED,
                ready_at=datetime.now(UTC),
                error_type=None,
                receipt=receipt,
            )
        with pytest.raises(MQException):
            await case.store.finish(
                claimed,
                state=OutboxState.PUBLISHED,
                ready_at=datetime.now(UTC),
                error_type=None,
                receipt=PublishReceipt(receipt.message_id, "stream_entry", "2-0"),
            )
        assert not await case.store.cancel(record.id)
        assert (await case.rows())[0].state == "published"


async def test_dead_and_cancelled_cleanup_preserves_unknown(outbox_case):
    case = outbox_case
    with case.enter():
        dead, cancelled, unknown = case.record(attempts=3), case.record(), case.record()
        for record in (dead, cancelled, unknown):
            await case.store.insert(record)
        assert await case.claim(dead.id) is None
        assert await case.store.cancel(cancelled.id)
        assert not await case.store.cancel(cancelled.id)
        claimed = await case.claim(unknown.id)
        await case.store.finish(
            claimed,
            state=OutboxState.UNKNOWN,
            ready_at=datetime.now(UTC),
            error_type="ConnectionError",
            receipt=None,
        )
        assert {row.state for row in await case.rows()} == {"dead", "cancelled", "unknown"}
        before = datetime.now(UTC) + timedelta(days=1)
        assert await case.store.cleanup(before=before, limit=1) == 1
        assert await case.store.cleanup(before=before, limit=10) == 1
        assert (await case.rows())[0].state == "unknown"


async def test_persistent_retry_keeps_large_signed_message_and_consumer_digest(outbox_case):
    from framework.starter_mq.definitions.enums.mq_backend import MQBackend

    case = outbox_case
    case.settings.backend = MQBackend.REDIS
    runtime = SimpleNamespace(
        settings=case.settings,
        codec=case.codec,
        phase="ready",
        outbox=case.store,
        database=case.database,
        wait_ready=AsyncMock(),
        publish_slots=asyncio.Semaphore(1),
    )
    bodies = []

    async def publish(destination, mode, body):
        bodies.append(body)
        if len(bodies) == 1:
            raise MQException(MQErrorCodes.CONFIRMATION)
        return "stream_entry", "1-0"

    async def call(awaitable):
        return await awaitable

    runtime.call = call
    runtime.backend = SimpleNamespace(publish=publish)
    mq = MQService()
    mq.runtime = runtime
    mq.prepare = AsyncMock(side_effect=AssertionError("不能重新 prepare"))
    outbox = OutboxService(mq)
    record = case.record(payload=b"x" * 100_000)
    with case.enter():
        await case.store.insert(record)
        with pytest.raises(MQException):
            await outbox.dispatch(record_id=record.id)
        row = (await case.rows())[0]
        assert row.state == "pending" and len(row.message) > 65536
        assert row.message == record.message.model_dump_json()
        await case.store.mapper.write(
            update(MqOutboxDO)
            .where(MqOutboxDO.record_id == record.id)
            .values(
                ready_at_us=case.store.date_utils.to_timestamp_micros(
                    datetime.now(UTC) - timedelta(seconds=1)
                )
            )
        )
        assert (await outbox.dispatch(record_id=record.id))["published"] == 1
        assert bodies[0] == bodies[1] == case.codec.encode(record.message.envelope)
        restored = case.codec.decode(bodies[1], "events")
        assert case.codec.digest(restored) == case.codec.digest(record.message.envelope)
        mq.prepare.assert_not_called()

    lock = SimpleNamespace(
        acquire=AsyncMock(return_value=True), release=AsyncMock(), release_required=True
    )
    runtime.replay = SimpleNamespace(
        key=lambda *args, **kwargs: "replay-key",
        lock=lambda key: lock,
        read=AsyncMock(
            return_value={
                "digest": case.codec.digest(record.message.envelope),
                "stage": "done",
                "attempt": 0,
            }
        ),
    )
    runtime.duplicates = 0
    definition = SimpleNamespace(
        external_authenticator=None, destination="events", key="worker", mode=MessageMode.STREAM
    )
    handler = SimpleNamespace(__mq_consumer__=definition)
    delivery = SimpleNamespace(
        body=bodies[1], retry=False, acknowledge=AsyncMock(), release=AsyncMock()
    )
    runner = ConsumerRunner(runtime)
    assert await runner.run(handler, delivery) == "settled"
    assert runtime.duplicates == 1
    delivery.acknowledge.assert_awaited_once()
    delivery.release.assert_not_awaited()


@pytest.mark.asyncio
async def test_outbox_mysql_guard_blocks_foreign_instance_and_failed_create_drop(
    tmp_path, monkeypatch
):
    """经由真实 outbox_case 夹具入口验证：非法前缀零连接、端口复用零建删库、建库失败零删库。"""
    import pymysql

    import fixtures.resource_ownership as ownership

    monkeypatch.setattr(ownership, "REPO_ROOT", tmp_path)
    temp_root = tmp_path / "Temp"
    res_root = temp_root / "outbox-res"
    mysql_data = res_root / "mysql/data"
    redis_dir = res_root / "redis"
    lock_dir = res_root / "locks"
    for folder in (mysql_data, redis_dir, lock_dir):
        folder.mkdir(parents=True)
    manifest = res_root / "resources.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "run_id": "run_outbox_guard_01",
                "resource_root": str(res_root),
                "lock_dir": str(lock_dir),
                "mysql_bin": str(tmp_path),
                "mysql_datadir": str(mysql_data),
                "mysql_pid_file": str(res_root / "mysql/mysqld.pid"),
                "mysql_port": 39281,
                "mysql_pid": 3001,
                "mysql_server_uuid": "expected-outbox-uuid",
                "redis_dir": str(redis_dir),
                "redis_dir_resolved": str(redis_dir),
                "redis_port": 39282,
                "redis_pid": 33002,
                "redis_server_pid": 3002,
                "redis_run_id": "expected-outbox-redis",
                "allowed_redis_dbs": [0],
            }
        ),
        encoding="utf-8",
    )
    connect_calls = []
    executed = []
    mode = {"server_uuid": "foreign-uuid", "fail_create": False}

    class FakeCursor:
        def __init__(self):
            self._row = None

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql):
            executed.append(sql)
            if sql.startswith("SELECT @@datadir"):
                self._row = (
                    str(mysql_data),
                    39281,
                    mode["server_uuid"],
                    str(res_root / "mysql/mysqld.pid"),
                    "run_outbox_guard_01",
                )
            elif sql.startswith("CREATE DATABASE") and mode["fail_create"]:
                raise RuntimeError("simulated create database failure")

        def fetchone(self):
            row, self._row = self._row, None
            return row

    class FakeConnection:
        def cursor(self):
            return FakeCursor()

        def close(self):
            pass

    def fake_connect(**kwargs):
        connect_calls.append(kwargs)
        return FakeConnection()

    monkeypatch.setattr(pymysql, "connect", fake_connect)
    monkeypatch.setenv("DUSHAN_SYSTEM_RESOURCES", str(manifest))
    fixture_fn = outbox_case.__wrapped__

    # 非法前缀在建连前直接抛 ValueError，零连接。
    monkeypatch.setenv("DUSHAN_TEST_DATABASE_PREFIX", "bad;drop_")
    with pytest.raises(ValueError):
        await anext(fixture_fn(SimpleNamespace(param="mysql"), tmp_path, lambda: tmp_path))
    assert connect_calls == []
    monkeypatch.delenv("DUSHAN_TEST_DATABASE_PREFIX", raising=False)

    # 实例 server_uuid 不匹配（端口复用）时零建库、零删库。
    mode.update(server_uuid="foreign-uuid", fail_create=False)
    with pytest.raises(ownership.ResourceOwnershipError, match="实时 MySQL 实例标识与清单不符"):
        await anext(fixture_fn(SimpleNamespace(param="mysql"), tmp_path, lambda: tmp_path))
    assert len(connect_calls) == 1
    assert all(not sql.startswith(("CREATE DATABASE", "DROP DATABASE")) for sql in executed)

    # 建库失败时零 DROP DATABASE。
    executed.clear()
    mode.update(server_uuid="expected-outbox-uuid", fail_create=True)
    with pytest.raises(RuntimeError, match="simulated create database failure"):
        await anext(fixture_fn(SimpleNamespace(param="mysql"), tmp_path, lambda: tmp_path))
    assert any(sql.startswith("CREATE DATABASE") for sql in executed)
    assert all(not sql.startswith("DROP DATABASE") for sql in executed)


@pytest.mark.parametrize("stage", ["schema", "startup", "reconnect"])
async def test_outbox_mysql_checks_schema_and_session_pool_before_use(
    stage, tmp_path, config_dir, monkeypatch, mysql_pool_stub
):
    resources = dict(mysql_port=3306, mysql_server_uuid="local", run_id="run_test")
    schema, primary = mysql_pool_stub(), mysql_pool_stub()
    module = sys.modules[__name__]
    monkeypatch.setenv("DUSHAN_SYSTEM_RESOURCES", "synthetic")
    monkeypatch.setattr(
        module, "owned_mysql_database", lambda **kw: nullcontext((resources, "owned", None))
    )
    ddl_engine = SimpleNamespace(
        sync_engine=schema.engine.sync_engine,
        dialect=SimpleNamespace(name="mysql"),
        begin=schema.engine.begin,
        dispose=schema.engine.dispose,
    )
    monkeypatch.setattr(module, "create_async_engine", lambda url: ddl_engine)
    monkeypatch.setattr(
        ConnectionFactory, "create", staticmethod(lambda source, settings: primary.engine)
    )
    if stage == "reconnect":
        async with asyncio.timeout(5), primary.engine.begin() as connection:
            await connection.run_sync(JobSignalDO.__table__.create)
        primary.operations.clear()
    if stage == "schema":
        schema.run = None
        error = "无法核实数据库实例或运行标记"
    else:
        error = "实际数据库实例或当前库与清单不一致"
        if stage == "startup":
            primary.database = "wrong"
    fixture = outbox_case.__wrapped__(SimpleNamespace(param="mysql"), tmp_path, config_dir)
    try:
        async with asyncio.timeout(10), aclosing(fixture):
            with pytest.raises(ResourceOwnershipError, match=error):
                case = await anext(fixture)
                if stage == "reconnect":
                    primary.instance = "switched"
                    with case.enter():
                        async with case.database.transaction() as session:
                            await session.execute(insert(JobSignalDO).values(id=1, revision=1))
                pytest.fail(
                    f"未拦截 {stage}，建表池 {schema.operations}，业务池 {primary.operations}"
                )
        checked = ["instance", "run", "owner"]
        assert schema.operations == (
            ["instance", "run"] if stage == "schema" else [*checked, "CREATE", "CREATE"]
        )
        assert schema.disposed == 1
        if stage == "schema":
            assert primary.operations == []
        else:
            assert primary.operations == (
                ["instance"] if stage == "startup" else [*checked, "instance"]
            )
            assert primary.disposed == 1
    finally:
        for pool in (schema, primary):
            if not pool.disposed:
                await asyncio.wait_for(pool.engine.dispose(), timeout=5)

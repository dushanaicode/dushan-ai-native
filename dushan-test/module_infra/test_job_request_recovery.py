import asyncio
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pymysql
import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from framework.starter_database.exception.database_error_translator import DatabaseErrorTranslator
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    DatabaseSettings,
    SessionProvider,
)
from framework.starter_di.context.application_state_enum import ApplicationStateEnum
from framework.starter_job.core.job_runtime import JobRuntime
from framework.starter_job.model.job_outcome import JobOutcome
from framework.starter_job.public import (
    JobDefinition,
    JobErrorCodes,
    JobException,
    JobRequest,
    JobSettings,
    JobState,
    JobTriggerKind,
)
from module_infra.dal.dataobject.job.job_request_do import JobRequestDO
from module_infra.dal.dataobject.job.job_schedule_do import JobScheduleDO
from module_infra.dal.dataobject.job.job_signal_do import JobSignalDO
from module_infra.service.job.job_request_service_impl import JobRequestServiceImpl


@pytest.fixture
async def request_store(tmp_path):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'recovery.sqlite').as_posix()}"
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            for model in (JobRequestDO, JobScheduleDO, JobSignalDO):
                await connection.run_sync(model.__table__.create)
    finally:
        await engine.dispose()
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(
        enabled=True,
        health_check_enabled=False,
        sources=[dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)],
    )
    database = SessionProvider(DatabaseSettings.model_validate(values))
    await database.open()
    try:
        with database.scope():
            store = JobRequestServiceImpl()
            store.database = database
            yield store
    finally:
        await database.close()


def request(identifier):
    now = datetime.now(UTC)
    definition = JobDefinition(
        id="1",
        handler_key="recovery",
        parameters={},
        cron="0 * * * *",
        enabled=True,
        revision="1",
        effective_at=now,
        max_instances=1,
        timeout_seconds=10.0,
        max_retries=1,
        retry_seconds=0.0,
        retry_backoff=1.0,
        stop_after_failure=False,
    )
    return JobRequest(
        request_id=identifier,
        definition=definition,
        trigger=JobTriggerKind.MANUAL,
        scheduled_at=now,
        ready_at=now,
        attempt=1,
    )


async def test_poll_does_not_lock_active_claims_for_an_empty_handover(request_store):
    store = request_store
    await store.submit(request("active"), pending_limit=10)
    first = await store.claim("current", exclude_jobs=frozenset(), now=datetime.now(UTC))
    assert first.request_id == "active"
    engine = store.database._registry.entries["primary"].engine.sync_engine
    updates = []

    def observe(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("UPDATE infra_job_request"):
            updates.append(statement)

    event.listen(engine, "before_cursor_execute", observe)
    try:
        assert await store.claim("current", exclude_jobs=frozenset(), now=datetime.now(UTC)) is None
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert not updates
    await store.finish("active", "current", JobState.SUCCEEDED)


async def test_retired_owner_can_settle_known_result_without_replaying_unknown(request_store):
    store = request_store
    first, second = request("first"), request("second")
    for item in (first, second):
        await store.submit(item, pending_limit=10)
    assert (
        await store.claim("old-owner", exclude_jobs=frozenset(), now=datetime.now(UTC))
    ).request_id == "first"
    assert (
        await store.claim("new-owner", exclude_jobs=frozenset(), now=datetime.now(UTC))
    ).request_id == "second"
    async with store.database.read_session(force_primary=True) as session:
        row = (
            await session.scalars(select(JobRequestDO).where(JobRequestDO.request_id == "first"))
        ).one()
        assert (row.state, row.owner) == ("unknown", "old-owner")
    with pytest.raises(JobException) as invalid:
        await store.finish("first", "new-owner", JobState.SUCCEEDED)
    assert invalid.value.error_code is JobErrorCodes.OWNER
    with pytest.raises(JobException):
        await store.retry(first, "old-owner")
    await store.finish("first", "old-owner", JobState.SUCCEEDED)
    await store.finish("second", "new-owner", JobState.SUCCEEDED)
    assert await store.claim("new-owner", exclude_jobs=frozenset(), now=datetime.now(UTC)) is None
    async with store.database.read_session(force_primary=True) as session:
        states = (
            await session.execute(
                select(JobRequestDO.request_id, JobRequestDO.state, JobRequestDO.owner).order_by(
                    JobRequestDO.request_id
                )
            )
        ).all()
        assert states == [("first", "succeeded", "old-owner"), ("second", "succeeded", "new-owner")]
    with pytest.raises(JobException):
        await store.finish("first", "old-owner", JobState.FAILED)


@pytest.mark.parametrize("fault", ["disconnect", "statement_timeout", "mixed_unknown"])
async def test_recovery_checkpoint_respects_read_failure_in_group(
    request_store, monkeypatch, fault
):
    store = request_store
    async with store.database.transaction() as session:
        session.add(JobSignalDO(id=1, revision=1))
    store.seen_revision = 1
    item = request("pending")
    await store.submit(item, pending_limit=10)
    definitions = (item.definition,)
    if fault == "mixed_unknown":
        definitions += (item.definition.model_copy(update={"id": "2"}),)

    original = store.checkpoint
    calls = []

    async def checkpoint(job_id):
        calls.append(job_id)
        if job_id == "2":
            raise DatabaseException(DatabaseErrorCodes.STATEMENT_TIMEOUT).set_outcome(
                TransactionOutcome.UNKNOWN
            )
        if len(calls) == 1:
            if fault == "statement_timeout":
                raise DatabaseErrorTranslator.translate_timeout(dialect="mysql", phase="execute")
            raise DatabaseErrorTranslator.translate(
                pymysql.err.OperationalError(2013, "lost connection"),
                dialect="mysql",
                phase="execute",
            )
        return await original(job_id)

    async def execute(claimed):
        runtime._stop.set()
        return JobOutcome(JobState.SUCCEEDED), None, False

    def lease():
        return SimpleNamespace(
            owner_token="owner",
            is_valid=True,
            release_required=True,
            acquire=AsyncMock(return_value=True),
            renew=AsyncMock(return_value=True),
            release=AsyncMock(),
        )

    monkeypatch.setattr(store, "checkpoint", checkpoint)
    settings = JobSettings.model_validate(ConfigFactory.values()["config"]["models"]["job"])
    schedule = SimpleNamespace(
        previous=lambda now: now - timedelta(days=1), next=lambda now: now + timedelta(days=1)
    )
    runtime = JobRuntime(
        settings=settings.model_copy(
            update={"owner_enabled": True, "reconnect_initial_seconds": 0.01, "poll_seconds": 0.01}
        ),
        application=SimpleNamespace(
            state=ApplicationStateEnum.READY,
            execution=nullcontext,
            tasks=SimpleNamespace(
                create_task=lambda fn, *args, name: asyncio.create_task(fn(*args), name=name)
            ),
        ),
        registry=SimpleNamespace(timezone="UTC", validate=lambda definition: schedule),
        definitions=SimpleNamespace(
            list_definitions=AsyncMock(return_value=definitions),
            get_definition=AsyncMock(return_value=item.definition),
        ),
        requests=store,
        records=None,
        security=None,
        cache=None,
        monitor=None,
    )
    invoke = AsyncMock(side_effect=execute)
    runtime.invoker = SimpleNamespace(_invoke_with_signal=invoke)
    monkeypatch.setattr(runtime, "_new_lease", lease)
    runtime.phase = "owner_lost"
    runtime.accepting = True
    try:
        async with asyncio.timeout(3):
            await runtime._loop()
            await asyncio.gather(*(task for _, task in runtime.running.values()))
        async with store.database.read_session(force_primary=True) as session:
            state = await session.scalar(
                select(JobRequestDO.state).where(JobRequestDO.request_id == item.request_id)
            )
        if fault == "mixed_unknown":
            assert calls == ["1", "2"]
            assert runtime.phase == "failed" and not runtime.owner
            assert isinstance(runtime.failure, ExceptionGroup)
            read, unknown = runtime.failure.exceptions
            assert unknown.outcome is TransactionOutcome.UNKNOWN
            group = ExceptionGroup("checkpoint", [read])
            assert not JobRuntime._is_fatal_failure(group)
            group.__cause__ = unknown
            assert JobRuntime._is_fatal_failure(group)
            group.__cause__ = None
            group.__context__ = unknown
            assert JobRuntime._is_fatal_failure(group)
            invoke.assert_not_awaited()
            assert state == "pending"
        else:
            assert calls == ["1", "1"]
            assert runtime.phase == "running" and runtime.owner and runtime.failure is None
            invoke.assert_awaited_once_with(item)
            assert state == "succeeded"
    finally:
        await runtime.close()


@pytest.mark.parametrize("failure", ["finish", "stop_definition"])
async def test_incomplete_failure_stop_never_dispatches_same_revision(
    request_store, monkeypatch, failure
):
    store = request_store
    async with store.database.transaction() as session:
        session.add(JobSignalDO(id=1, revision=1))
    store.seen_revision = 1
    definition = request("first").definition.model_copy(
        update={"max_retries": 0, "stop_after_failure": True}
    )
    for key in ("first", "second"):
        await store.submit(
            request(key).model_copy(update={"definition": definition}), pending_limit=10
        )

    error = DatabaseException(DatabaseErrorCodes.STATEMENT_TIMEOUT).set_outcome(
        TransactionOutcome.ROLLED_BACK
    )
    stop = AsyncMock()
    if failure == "finish":
        monkeypatch.setattr(store, "finish", AsyncMock(side_effect=error))
    else:
        stop.side_effect = error
    invoked = []

    async def execute(item):
        invoked.append(item.request_id)
        if item.request_id == "second":
            runtime._stop.set()
            return JobOutcome(JobState.SUCCEEDED), None, False
        return JobOutcome(JobState.UNKNOWN), None, False

    async def acquire():
        runtime.lease = SimpleNamespace(is_valid=True, owner_token="new-owner")
        runtime.owner, runtime.phase, runtime.failure = True, "running", None

    settings = JobSettings.model_validate(ConfigFactory.values()["config"]["models"]["job"])
    runtime = JobRuntime(
        settings=settings.model_copy(
            update={"owner_enabled": True, "poll_seconds": 0.01, "reconciliation_seconds": 60}
        ),
        application=SimpleNamespace(
            state=ApplicationStateEnum.READY,
            execution=nullcontext,
            tasks=SimpleNamespace(
                create_task=lambda fn, *args, name: asyncio.create_task(fn(*args), name=name)
            ),
        ),
        registry=SimpleNamespace(timezone="UTC", validate=lambda value: None),
        definitions=SimpleNamespace(
            get_definition=AsyncMock(return_value=definition), stop_definition=stop
        ),
        requests=store,
        records=None,
        security=None,
        cache=None,
        monitor=None,
    )
    runtime.invoker = SimpleNamespace(_invoke_with_signal=execute)
    runtime.lease = SimpleNamespace(is_valid=True, owner_token="owner")
    runtime.owner = runtime.accepting = True
    runtime.phase = "running"
    runtime.plans[definition.id] = definition
    monkeypatch.setattr(runtime, "_recover_owner", acquire)

    async with asyncio.timeout(3):
        await runtime._loop()
        await asyncio.gather(
            *(task for _, task in runtime.running.values()), return_exceptions=True
        )
    assert invoked == ["first"]
    assert runtime.phase == "failed" and not runtime.owner
    assert JobRuntime._is_fatal_failure(runtime.failure)
    assert runtime.failure.__cause__ is error
    if failure == "finish":
        stop.assert_not_awaited()
    else:
        stop.assert_awaited_once_with(definition.id, definition.revision)
    async with store.database.read_session(force_primary=True) as session:
        states = (
            await session.execute(
                select(JobRequestDO.request_id, JobRequestDO.state).order_by(
                    JobRequestDO.request_id
                )
            )
        ).all()
    assert states == [
        ("first", "claimed" if failure == "finish" else "unknown"),
        ("second", "pending"),
    ]


async def test_inflight_runtime_uses_original_token_after_real_store_takeover(request_store):
    store = request_store
    first, second = request("inflight"), request("next")
    for item in (first, second):
        await store.submit(item, pending_limit=10)
    claimed = await store.claim("old-owner", exclude_jobs=frozenset(), now=datetime.now(UTC))
    entered, release = asyncio.Event(), asyncio.Event()

    async def execute(request):
        assert request is claimed
        entered.set()
        await asyncio.wait_for(release.wait(), 5)
        return JobOutcome(JobState.SUCCEEDED), None, False

    settings = JobSettings.model_validate(ConfigFactory.values()["config"]["models"]["job"])
    runtime = JobRuntime(
        settings=settings,
        application=None,
        registry=SimpleNamespace(timezone="UTC", validate=lambda value: None),
        definitions=SimpleNamespace(get_definition=AsyncMock(return_value=first.definition)),
        requests=store,
        records=None,
        security=None,
        cache=None,
        monitor=None,
    )
    runtime.invoker = SimpleNamespace(_invoke_with_signal=execute)
    original = SimpleNamespace(owner_token="old-owner", is_valid=True)
    runtime.owner = runtime.accepting = True
    runtime.lease = original
    task = asyncio.create_task(runtime._execute_request(claimed, original))
    runtime.running[first.request_id] = (first.definition.id, task)
    runtime.counts[first.definition.id] = 1
    try:
        await asyncio.wait_for(entered.wait(), 2)
        next_request = await store.claim(
            "new-owner", exclude_jobs=frozenset(), now=datetime.now(UTC)
        )
        assert next_request.request_id == second.request_id
        runtime.lease = SimpleNamespace(owner_token="new-owner", is_valid=True)
        release.set()
        await asyncio.wait_for(task, 2)
        runtime._completed(first.request_id, task, original)
        assert runtime.owner and runtime.failure is None and not runtime.running
        await store.finish(second.request_id, "new-owner", JobState.SUCCEEDED)
        async with store.database.read_session(force_primary=True) as session:
            rows = (
                await session.execute(
                    select(
                        JobRequestDO.request_id, JobRequestDO.state, JobRequestDO.owner
                    ).order_by(JobRequestDO.request_id)
                )
            ).all()
            assert rows == [
                ("inflight", "succeeded", "old-owner"),
                ("next", "succeeded", "new-owner"),
            ]
        assert (
            await store.claim("new-owner", exclude_jobs=frozenset(), now=datetime.now(UTC)) is None
        )
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)

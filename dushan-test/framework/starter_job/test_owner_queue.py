import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException
from framework.starter_job.core.job_runtime import JobRuntime
from framework.starter_job.core.job_service import JobService
from framework.starter_job.definitions.constants.job_error_codes import JobErrorCodes
from framework.starter_job.definitions.enums.job_trigger_kind import JobTriggerKind
from framework.starter_job.exception.job_exception import JobException
from framework.starter_job.exception.job_result_unknown import JobResultUnknown
from framework.starter_job.model.job_request import JobRequest
from server.starter_server import StarterServer

from .test_runtime import wait_state


@pytest.mark.parametrize("operation", ["consume_changes", "claim"])
async def test_owner_recovers_after_database_failure(job_case, monkeypatch, operation):
    runtime = job_case.runtime
    original = getattr(runtime.requests, operation)
    previous = runtime.lease
    interrupted = asyncio.Event()

    async def fail_once(*args, **kwargs):
        if not interrupted.is_set():
            interrupted.set()
            if operation == "claim":
                raise DatabaseException(DatabaseErrorCodes.DEADLOCK).set_outcome(
                    TransactionOutcome.ROLLED_BACK
                )
            raise DatabaseException(
                DatabaseErrorCodes.CONNECTION_FAILED,
                context={"dialect": "mysql", "vendor_code": 2013},
            )
        return await original(*args, **kwargs)

    monkeypatch.setattr(runtime.requests, operation, fail_once)
    async with asyncio.timeout(5):
        await interrupted.wait()
        while runtime.lease is previous or not runtime.is_ready:
            assert not runtime._loop_task.done()
            await asyncio.sleep(0.01)
    assert runtime.owner and runtime.failure is None
    with job_case.app.state.application_context.execution():
        await job_case.service.save(job_case.definition())
        request = await job_case.service.trigger("job")
    await wait_state(job_case, request, "succeeded")
    assert job_case.probe.runs == [(request, 1)]


def test_database_recovery_does_not_retry_auth_or_unknown_commit():
    def disconnect(code):
        return DatabaseException(
            DatabaseErrorCodes.CONNECTION_FAILED,
            context={"dialect": "mysql", "vendor_code": code},
        )

    outage = disconnect(2003).set_outcome(TransactionOutcome.NOT_EXECUTED)
    for error in (
        disconnect(2013),
        DatabaseException(DatabaseErrorCodes.POOL_TIMEOUT),
        DatabaseException(DatabaseErrorCodes.STATEMENT_TIMEOUT),
    ):
        assert JobRuntime._is_fatal_failure(error)
        assert not JobRuntime._is_fatal_failure(error.set_outcome(TransactionOutcome.ROLLED_BACK))
    assert JobRuntime._is_fatal_failure(JobException(JobErrorCodes.CONFIGURATION))
    assert not JobRuntime._is_fatal_failure(outage)
    assert JobRuntime._is_fatal_failure(disconnect(2013).set_outcome(TransactionOutcome.UNKNOWN))
    deadlock = DatabaseException(DatabaseErrorCodes.DEADLOCK)
    assert JobRuntime._is_fatal_failure(deadlock)
    assert JobRuntime._is_fatal_failure(deadlock.set_outcome(TransactionOutcome.UNKNOWN))
    denied = disconnect(1045)
    assert JobRuntime._is_fatal_failure(denied)
    denied.set_outcome(TransactionOutcome.NOT_EXECUTED)
    assert JobRuntime._is_fatal_failure(denied)
    assert JobRuntime._is_fatal_failure(ExceptionGroup("mixed", [outage, denied]))


@pytest.mark.parametrize("error_type", [TimeoutError, ConnectionError])
async def test_failed_control_write_without_database_result_is_fatal(job_case, error_type):
    runtime = job_case.runtime

    async def write():
        raise error_type()

    with pytest.raises(JobResultUnknown) as failure:
        await runtime._call(write)
    assert isinstance(failure.value.__cause__, error_type)
    assert JobRuntime._is_fatal_failure(failure.value)


async def test_two_applications_have_one_owner_and_shared_manual_queue(job_case):
    case = job_case
    other = StarterServer.create_app(base_dir=case.config_path, environ={})
    async with other.router.lifespan_context(other):
        assert case.runtime.owner and not other.state.job.owner
        with case.app.state.application_context.execution():
            await case.service.save(case.definition())
        with other.state.application_context.execution():
            service = other.state.application_context.container.get(JobService)
            request = await service.trigger("job")
        await wait_state(case, request, "succeeded")
        assert case.probe.runs == [(request, 1)]
        with other.state.application_context.execution():
            assert not other.state.application_context.container.get(case.module.Probe).runs


async def test_manual_and_scheduled_requests_share_instance_limit(job_case):
    case = job_case
    definition = case.definition(parameters={"mode": "wait"})
    with case.app.state.application_context.execution():
        await case.service.save(definition)
        first = await case.service.trigger("job")
    await asyncio.wait_for(case.probe.entered.wait(), 3)
    now = datetime.now(UTC)
    scheduled = JobRequest(
        request_id="scheduled-control",
        definition=definition,
        trigger=JobTriggerKind.SCHEDULED,
        scheduled_at=now,
        ready_at=now,
        attempt=1,
    )
    with case.app.state.application_context.execution():
        await case.runtime.requests.submit(scheduled, pending_limit=10)
        third = await case.service.trigger("job")
    case.probe.release.set()
    for identifier in (first, scheduled.request_id, third):
        await wait_state(case, identifier, "succeeded")
    assert case.probe.peak == 1
    assert len(case.probe.runs) == 3


@pytest.mark.parametrize("job_case", [{"owner": False, "capacity": 1}], indirect=True)
async def test_request_capacity_is_enforced_without_owner(job_case):
    case = job_case
    with case.app.state.application_context.execution():
        await case.service.save(case.definition())
        await case.service.trigger("job")
        with pytest.raises(JobException) as failure:
            await case.service.trigger("job")
        assert failure.value.error_code is JobErrorCodes.CAPACITY
    assert not case.probe.runs


async def test_lease_loss_pauses_then_recovers_pending_execution(job_case):
    case = job_case
    with case.app.state.application_context.execution():
        await case.service.save(case.definition())
        client = case.runtime.cache.get_client(case.runtime.settings.owner_key())
        await client.set(case.runtime.lease.key, "different-owner", px=2000)
    async with asyncio.timeout(3):
        while case.runtime.owner:
            await asyncio.sleep(0.01)
    with case.app.state.application_context.execution():
        request = await case.service.trigger("job")
    async with case.engine.connect() as connection:
        assert (
            await connection.scalar(
                select(case.module.RequestRow.state).where(
                    case.module.RequestRow.request_key == request
                )
            )
            == "pending"
        )
    assert not case.probe.runs
    await wait_state(case, request, "succeeded")
    assert case.runtime.owner and case.runtime.phase == "running"
    assert case.probe.runs == [(request, 1)]


async def test_reacquiring_owner_does_not_change_inflight_request_identity(job_case):
    case = job_case
    with case.app.state.application_context.execution():
        await case.service.save(case.definition(parameters={"mode": "wait"}))
        first = await case.service.trigger("job")
    await asyncio.wait_for(case.probe.entered.wait(), 3)
    previous_lease = case.runtime.lease
    with case.app.state.application_context.execution():
        client = case.runtime.cache.get_client(case.runtime.settings.owner_key())
        await client.delete(previous_lease.key)
    async with asyncio.timeout(4):
        while case.runtime.lease is previous_lease or case.runtime.phase != "running":
            await asyncio.sleep(0.01)
    assert case.runtime.lease.owner_token != previous_lease.owner_token
    with case.app.state.application_context.execution():
        second = await case.service.trigger("job")
    case.probe.release.set()
    await wait_state(case, first, "succeeded")
    await wait_state(case, second, "succeeded")
    async with case.engine.connect() as connection:
        claimed_owner = await connection.scalar(
            select(case.module.RequestRow.owner).where(case.module.RequestRow.request_key == first)
        )
    assert claimed_owner == previous_lease.owner_token
    assert case.runtime.owner and case.runtime.failure is None
    assert case.probe.runs == [(first, 1), (second, 1)]
    assert case.probe.peak == 1


async def test_standby_automatically_takes_over_released_owner(job_case):
    case = job_case
    other = StarterServer.create_app(base_dir=case.config_path, environ={})
    async with other.router.lifespan_context(other):
        assert case.runtime.owner and not other.state.job.owner
        with case.app.state.application_context.execution():
            await case.service.save(case.definition())
        await case.runtime.close()
        async with asyncio.timeout(4):
            while other.state.job.phase != "running":
                await asyncio.sleep(0.01)
        with other.state.application_context.execution():
            service = other.state.application_context.container.get(JobService)
            probe = other.state.application_context.container.get(case.module.Probe)
            request = await service.trigger("job")
        await wait_state(case, request, "succeeded")
        assert other.state.job.owner and not case.runtime.owner
        assert probe.runs == [(request, 1)] and not case.probe.runs


@pytest.mark.parametrize("job_case", [{"reconnect_initial_seconds": 0.2}], indirect=True)
async def test_lease_switch_during_definition_fetch_blocks_old_owner_and_preserves_unknown(
    job_case,
):
    case = job_case
    other = StarterServer.create_app(base_dir=case.config_path, environ={})
    async with other.router.lifespan_context(other):
        assert case.runtime.owner and not other.state.job.owner
        with case.app.state.application_context.execution():
            await case.service.save(case.definition())
        gate = asyncio.Event()
        case.probe.definition_wait = gate
        try:
            with other.state.application_context.execution():
                other_service = other.state.application_context.container.get(JobService)
                other_probe = other.state.application_context.container.get(case.module.Probe)
                first = await other_service.trigger("job")
            await asyncio.wait_for(case.probe.definition_entered.wait(), timeout=10.0)
            case.runtime.settings = case.runtime.settings.model_copy(
                update={"owner_enabled": False}
            )
            with case.app.state.application_context.execution():
                client = case.runtime.cache.get_client(case.runtime.settings.owner_key())
                await client.delete(case.runtime.lease.key)
            async with asyncio.timeout(10.0):
                while case.runtime.owner or not (
                    other.state.job.owner and other.state.job.phase == "running"
                ):
                    await asyncio.sleep(0.01)
            await wait_state(case, first, "unknown")
            gate.set()
            async with asyncio.timeout(10.0):
                while case.runtime.running:
                    await asyncio.sleep(0.01)
        finally:
            case.probe.definition_wait = None
            gate.set()

        assert not case.probe.runs
        assert not other_probe.runs
        assert case.runtime.failure is None
        async with case.engine.connect() as connection:
            state = await connection.scalar(
                select(case.module.RequestRow.state).where(
                    case.module.RequestRow.request_key == first
                )
            )
        assert state == "unknown"

        with other.state.application_context.execution():
            second = await other_service.trigger("job")
        await wait_state(case, second, "succeeded")
        assert other_probe.runs == [(second, 1)]
        assert not case.probe.runs


@pytest.mark.parametrize("job_case", [{"reconnect_initial_seconds": 0.2}], indirect=True)
async def test_lease_loss_during_definition_fetch_before_takeover_returns_pending_once(job_case):
    case = job_case
    definition = case.definition()
    with case.app.state.application_context.execution():
        await case.service.save(definition)
    gate = asyncio.Event()
    case.probe.definition_wait = gate
    now = datetime.now(UTC)
    request = JobRequest(
        request_id="def-fetch-return",
        definition=definition,
        trigger=JobTriggerKind.MANUAL,
        scheduled_at=now,
        ready_at=now,
        attempt=1,
    )
    lease_key = case.runtime.lease.key
    try:
        with case.app.state.application_context.execution():
            await case.runtime.requests.submit(request, pending_limit=10)
        await asyncio.wait_for(case.probe.definition_entered.wait(), timeout=10.0)
        with case.app.state.application_context.execution():
            client = case.runtime.cache.get_client(case.runtime.settings.owner_key())
            await client.set(lease_key, "external-holder", px=30000)
        async with asyncio.timeout(10.0):
            while case.runtime.owner:
                await asyncio.sleep(0.01)
        gate.set()
        async with asyncio.timeout(10.0):
            while case.runtime.running:
                await asyncio.sleep(0.01)
        await wait_state(case, request.request_id, "pending")
        assert not case.probe.runs
        assert case.runtime.failure is None
        with case.app.state.application_context.execution():
            client = case.runtime.cache.get_client(case.runtime.settings.owner_key())
            await client.delete(lease_key)
    finally:
        case.probe.definition_wait = None
        gate.set()

    await wait_state(case, request.request_id, "succeeded")
    assert case.probe.runs == [(request.request_id, 1)]
    assert case.runtime.failure is None

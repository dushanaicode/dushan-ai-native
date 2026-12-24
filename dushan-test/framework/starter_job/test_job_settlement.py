import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.after_commit_exception import AfterCommitException
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_job.core.job_invoker import JobInvoker
from framework.starter_job.core.job_runtime import JobRuntime
from framework.starter_job.core.job_settlement import classify_job_failure
from framework.starter_job.definitions.constants.job_error_codes import JobErrorCodes
from framework.starter_job.definitions.enums.job_state import JobState
from framework.starter_job.definitions.enums.job_trigger_kind import JobTriggerKind
from framework.starter_job.exception.job_exception import JobException
from framework.starter_job.exception.job_result_unknown import JobResultUnknown
from framework.starter_job.handler.job_handler import JobHandler
from framework.starter_job.model.job_definition import JobDefinition
from framework.starter_job.model.job_request import JobRequest

pytestmark = pytest.mark.unit


class _Span:
    def __init__(self, *, exit_error=None):
        self.exit_error = exit_error

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.exit_error is not None:
            raise self.exit_error
        return False


def _make_request(*, max_retries=2, stop_after_failure=False, timeout_seconds=5.0):
    now = datetime.now(UTC)
    definition = JobDefinition(
        id="job-1",
        handler_key="demo",
        parameters={},
        cron="0 0 1 1 *",
        enabled=True,
        revision="rev-1",
        effective_at=now,
        max_instances=1,
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        retry_seconds=0.1,
        retry_backoff=2.0,
        stop_after_failure=stop_after_failure,
    )
    return JobRequest(
        request_id="req-1",
        definition=definition,
        trigger=JobTriggerKind.MANUAL,
        scheduled_at=now,
        ready_at=now,
        attempt=1,
    )


def _make_runtime_and_invoker(
    handler_instance,
    *,
    span_exit_error=None,
    security_run=None,
    record_side_effect=None,
):
    handler_type = type(handler_instance)
    handler_type.__job__ = SimpleNamespace(
        key="demo",
        source="job-source",
        capability="job:execute",
    )
    settings = SimpleNamespace(
        record_timeout_seconds=1.0,
        command_timeout_seconds=1.0,
        result_max_length=256,
        misfire_grace_seconds=60.0,
        max_retry_seconds=10.0,
    )
    recorded = []

    async def save_record(record):
        if record_side_effect is not None:
            result = record_side_effect(record)
            if asyncio.iscoroutine(result):
                await result
        recorded.append(record)

    async def default_run_workload(source, callback, *args, capability, domain=None, **kwargs):
        return await callback(*args, **kwargs)

    security = SimpleNamespace(
        run_workload=AsyncMock(
            side_effect=default_run_workload if security_run is None else security_run
        )
    )
    application = SimpleNamespace(container=SimpleNamespace(get=lambda key: handler_instance))
    registry = SimpleNamespace(
        require=lambda key: handler_type,
        parameters=lambda definition: definition.parameters,
        validate=lambda definition: None,
    )
    records = SimpleNamespace(record=AsyncMock(side_effect=save_record))
    monitor = SimpleNamespace(span=lambda *args, **kwargs: _Span(exit_error=span_exit_error))
    invoker = JobInvoker(application, security, registry, records, settings, monitor)

    runtime = JobRuntime.__new__(JobRuntime)
    runtime.settings = settings
    runtime.registry = registry
    runtime.invoker = invoker
    runtime.owner = True
    runtime.accepting = True
    runtime.observation_failures = 0
    runtime.scheduler = SimpleNamespace(get_job=lambda job_id: None, remove_job=lambda job_id: None)
    lease = SimpleNamespace(owner_token="owner-1", is_valid=True)
    runtime.lease = lease
    runtime.requests = SimpleNamespace(
        retry=AsyncMock(),
        finish=AsyncMock(),
    )
    runtime.definitions = SimpleNamespace(
        get_definition=AsyncMock(),
        stop_definition=AsyncMock(),
    )
    return runtime, invoker, lease, recorded


def _irreversible_errors():
    unknown_db = DatabaseException(DatabaseErrorCodes.CONNECTION_FAILED).set_outcome(
        TransactionOutcome.UNKNOWN
    )
    committed_db = DatabaseException(DatabaseErrorCodes.CONNECTION_FAILED).set_outcome(
        TransactionOutcome.COMMITTED
    )
    after_commit = AfterCommitException(cause=RuntimeError("after commit failed"))
    wrapped = RuntimeError("wrapped commit failure")
    wrapped.__cause__ = unknown_db
    grouped = BaseExceptionGroup("group", [RuntimeError("aux"), unknown_db])
    return [unknown_db, committed_db, after_commit, wrapped, grouped]


@pytest.mark.parametrize("error", _irreversible_errors())
async def test_irreversible_database_outcomes_mark_unknown_without_on_error_or_retry(error):
    on_error_calls = []

    class Handler(JobHandler):
        async def execute(self, parameters, context):
            raise error

        async def on_error(self, err, context):
            on_error_calls.append(err)
            return JobState.FAILED

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition

    await runtime._execute_request(request, lease)

    assert not on_error_calls
    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.UNKNOWN
    )
    assert recorded[0].state is JobState.UNKNOWN


@pytest.mark.parametrize(
    "outcome", [TransactionOutcome.ROLLED_BACK, TransactionOutcome.NOT_EXECUTED]
)
async def test_rolled_back_and_not_executed_database_errors_allow_retry(outcome):
    class Handler(JobHandler):
        async def execute(self, parameters, context):
            error = DatabaseException(DatabaseErrorCodes.DEADLOCK).set_outcome(outcome)
            error.retryable = True
            raise error

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition

    await runtime._execute_request(request, lease)

    runtime.requests.retry.assert_awaited_once()
    runtime.requests.finish.assert_not_awaited()
    assert recorded[0].state is JobState.FAILED


@pytest.mark.parametrize(
    "post_error", [RuntimeError("post failed"), TimeoutError(), asyncio.CancelledError()]
)
async def test_post_execute_failure_marks_job_unknown_without_retry(post_error):
    on_error_calls = []

    class Handler(JobHandler):
        async def execute(self, parameters, context):
            return "committed"

        async def post_execute(self, result, context):
            raise post_error

        async def on_error(self, err, context):
            on_error_calls.append(err)
            return JobState.FAILED

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition

    if isinstance(post_error, asyncio.CancelledError):
        with pytest.raises(asyncio.CancelledError):
            await runtime._execute_request(request, lease)
    else:
        await runtime._execute_request(request, lease)

    assert not on_error_calls
    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.UNKNOWN
    )
    assert recorded[0].state is JobState.UNKNOWN


@pytest.mark.parametrize(
    "hook_behavior",
    [
        lambda err, ctx: JobState.UNKNOWN,
        lambda err, ctx: (_ for _ in ()).throw(JobResultUnknown("hook uncertain")),
        lambda err, ctx: (_ for _ in ()).throw(
            DatabaseException(DatabaseErrorCodes.CONNECTION_FAILED).set_outcome(
                TransactionOutcome.UNKNOWN
            )
        ),
    ],
)
async def test_on_error_unknown_return_or_irreversible_failure_preserves_unknown(hook_behavior):
    class Handler(JobHandler):
        async def execute(self, parameters, context):
            raise _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=True)

        async def on_error(self, err, context):
            return hook_behavior(err, context)

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition

    await runtime._execute_request(request, lease)

    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.UNKNOWN
    )
    assert recorded[0].state is JobState.UNKNOWN


@pytest.mark.parametrize("failure_layer", ["span_exit", "security_exit"])
async def test_scope_exit_failure_after_success_preserves_succeeded_without_retry(failure_layer):
    class Handler(JobHandler):
        async def execute(self, parameters, context):
            return "ok"

    async def failing_security_exit(source, callback, *args, capability, domain=None, **kwargs):
        await callback(*args, **kwargs)
        raise RuntimeError("security exit failed")

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(
        Handler(),
        span_exit_error=RuntimeError("span exit failed") if failure_layer == "span_exit" else None,
        security_run=failing_security_exit if failure_layer == "security_exit" else None,
    )
    runtime.definitions.get_definition.return_value = request.definition

    await runtime._execute_request(request, lease)

    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.SUCCEEDED
    )
    assert recorded[0].state is JobState.SUCCEEDED
    assert runtime.observation_failures == 1


async def test_cancellation_during_execute_marks_unknown_finishes_and_propagates():
    entered = asyncio.Event()

    class Handler(JobHandler):
        async def execute(self, parameters, context):
            entered.set()
            await asyncio.Future()

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition

    task = asyncio.create_task(runtime._execute_request(request, lease))
    await asyncio.wait_for(entered.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.UNKNOWN
    )
    assert recorded[0].state is JobState.UNKNOWN


@pytest.mark.parametrize("where", ["security_exit", "record"])
@pytest.mark.parametrize("signal_factory", [asyncio.CancelledError, lambda: SystemExit(3)])
async def test_exit_signal_during_scope_exit_or_record_settles_before_propagating(
    where, signal_factory
):
    class Handler(JobHandler):
        async def execute(self, parameters, context):
            return "done"

    async def security_exit_signal(source, callback, *args, capability, domain=None, **kwargs):
        await callback(*args, **kwargs)
        raise signal_factory()

    def record_signal(record):
        raise signal_factory()

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(
        Handler(),
        security_run=security_exit_signal if where == "security_exit" else None,
        record_side_effect=record_signal if where == "record" else None,
    )
    runtime.definitions.get_definition.return_value = request.definition

    expected_type = (
        asyncio.CancelledError
        if isinstance(signal_factory(), asyncio.CancelledError)
        else SystemExit
    )
    with pytest.raises(expected_type):
        await runtime._execute_request(request, lease)

    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.SUCCEEDED
    )
    if where == "security_exit":
        assert recorded[0].state is JobState.SUCCEEDED


async def test_sync_thread_timeout_propagates_external_cancel_after_settlement():
    import threading

    entered = threading.Event()
    release = threading.Event()

    class BlockingHandler(JobHandler):
        def execute(self, parameters, context):
            entered.set()
            release.wait(5)
            return "late"

    request = _make_request(max_retries=2, timeout_seconds=0.03)
    runtime, invoker, lease, recorded = _make_runtime_and_invoker(BlockingHandler())
    runtime.definitions.get_definition.return_value = request.definition

    task = asyncio.create_task(runtime._execute_request(request, lease))
    async with asyncio.timeout(2):
        while not invoker.timed_out_threads:
            await asyncio.sleep(0.005)
    task.cancel()
    await asyncio.sleep(0)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert invoker.running_threads == 0
    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.UNKNOWN
    )
    assert recorded[0].state is JobState.UNKNOWN


async def test_on_error_cancellation_does_not_inflate_observation_failures():
    entered = asyncio.Event()

    class Handler(JobHandler):
        async def execute(self, parameters, context):
            raise _make_job_database_error(TransactionOutcome.NOT_EXECUTED, retryable=True)

        async def on_error(self, err, context):
            entered.set()
            await asyncio.Future()

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition

    task = asyncio.create_task(runtime._execute_request(request, lease))
    await asyncio.wait_for(entered.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.UNKNOWN
    )
    assert recorded[0].state is JobState.UNKNOWN
    assert runtime.observation_failures == 0


@pytest.mark.parametrize("failure_layer", ["span_exit", "security_exit"])
@pytest.mark.parametrize(
    ("exit_error", "expected_state"),
    [
        (JobResultUnknown("exit uncertain"), JobState.UNKNOWN),
        (
            DatabaseException(DatabaseErrorCodes.CONNECTION_FAILED).set_outcome(
                TransactionOutcome.UNKNOWN
            ),
            JobState.UNKNOWN,
        ),
        (AfterCommitException(cause=RuntimeError("after commit")), JobState.SUCCEEDED),
    ],
)
async def test_scope_exit_explicit_unknown_escalates_succeeded_while_after_commit_keeps_succeeded(
    failure_layer, exit_error, expected_state
):
    class Handler(JobHandler):
        async def execute(self, parameters, context):
            return "ok"

    async def failing_security_exit(source, callback, *args, capability, domain=None, **kwargs):
        await callback(*args, **kwargs)
        raise exit_error

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(
        Handler(),
        span_exit_error=exit_error if failure_layer == "span_exit" else None,
        security_run=failing_security_exit if failure_layer == "security_exit" else None,
    )
    runtime.definitions.get_definition.return_value = request.definition

    await runtime._execute_request(request, lease)

    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, expected_state
    )
    assert recorded[0].state is expected_state
    assert runtime.observation_failures == 1


@pytest.mark.parametrize("failure_layer", ["span_exit", "security_exit"])
async def test_scope_exit_mixed_signal_and_unknown_group_escalates_and_propagates(failure_layer):
    mixed = BaseExceptionGroup("mix", [asyncio.CancelledError(), JobResultUnknown("uncertain")])

    class Handler(JobHandler):
        async def execute(self, parameters, context):
            return "ok"

    async def failing_security_exit(source, callback, *args, capability, domain=None, **kwargs):
        await callback(*args, **kwargs)
        raise mixed

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(
        Handler(),
        span_exit_error=mixed if failure_layer == "span_exit" else None,
        security_run=failing_security_exit if failure_layer == "security_exit" else None,
    )
    runtime.definitions.get_definition.return_value = request.definition

    with pytest.raises(BaseExceptionGroup) as caught:
        await runtime._execute_request(request, lease)
    assert caught.value is mixed

    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.UNKNOWN
    )
    assert recorded[0].state is JobState.UNKNOWN


async def test_scoped_commit_reply_loss_ignores_concurrent_background_commits(monkeypatch):
    from sqlalchemy.exc import DBAPIError

    from framework.starter_database.definitions.constants.database_error_codes import (
        DatabaseErrorCodes,
    )
    from framework.starter_database.exception.database_error_translator import (
        DatabaseErrorTranslator,
    )
    from framework.starter_database.exception.transaction_outcome import TransactionOutcome
    from framework.starter_database.session.managed_async_session import ManagedAsyncSession
    from starter_job.test_outcomes_transactions import _ScopedCommitReplyLoss

    committed: list[int] = []

    async def original_commit(session):
        await asyncio.sleep(0.002)
        committed.append(id(session))

    original_class_commit = ManagedAsyncSession.commit
    commit_fault = _ScopedCommitReplyLoss(original_commit)
    business_session = object.__new__(ManagedAsyncSession)
    background_sessions = [object.__new__(ManagedAsyncSession) for _ in range(10)]

    async def run_background():
        for session in background_sessions:
            await session.commit()

    async def run_business():
        # 模拟真库 begin() 期间让出事件循环，并发后台循环在此窗口频繁提交。
        await asyncio.sleep(0.005)
        commit_fault.arm(business_session)
        with pytest.raises(DBAPIError) as caught:
            await business_session.commit()
        assert caught.value.orig.sqlstate == "08006"
        translated = DatabaseErrorTranslator.translate_commit_failure(caught.value, dialect="mysql")
        assert translated.error_code == DatabaseErrorCodes.CONNECTION_FAILED
        assert translated.outcome is TransactionOutcome.UNKNOWN
        assert translated.retryable is False
        # 业务会话仅触发一次回包丢失，后续普通提交不受影响。
        await business_session.commit()

    with monkeypatch.context() as scoped_patch:
        scoped_patch.setattr(ManagedAsyncSession, "commit", commit_fault)
        await asyncio.gather(run_background(), run_business())

    assert ManagedAsyncSession.commit is original_class_commit
    assert committed.count(id(business_session)) == 2
    assert set(committed) == {id(business_session), *(id(s) for s in background_sessions)}


@pytest.mark.parametrize("trigger", [JobTriggerKind.MANUAL, JobTriggerKind.SCHEDULED])
@pytest.mark.parametrize("loss_mode", ["owner_false", "lease_expired", "lease_replaced"])
@pytest.mark.parametrize("definition_stale", [False, True])
async def test_lease_loss_during_definition_fetch_prevents_execution_and_returns_owned_request(
    trigger, loss_mode, definition_stale
):
    entered = asyncio.Event()
    release = asyncio.Event()
    executed = []

    class Handler(JobHandler):
        async def execute(self, parameters, context):
            executed.append((context.request_id, context.attempt))
            return "side-effect"

    request = _make_request(max_retries=2).model_copy(update={"trigger": trigger})
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())

    async def slow_get_definition(job_id):
        entered.set()
        await asyncio.wait_for(release.wait(), timeout=2.0)
        if definition_stale:
            return None
        return request.definition

    runtime.definitions.get_definition = AsyncMock(side_effect=slow_get_definition)

    task = asyncio.create_task(runtime._execute_request(request, lease))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        if loss_mode == "owner_false":
            runtime.owner = False
        elif loss_mode == "lease_expired":
            lease.is_valid = False
        else:
            runtime.lease = SimpleNamespace(owner_token="owner-2", is_valid=True)
        release.set()
        await asyncio.wait_for(task, timeout=2.0)
    finally:
        release.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    assert not executed
    assert not recorded
    runtime.requests.retry.assert_awaited_once_with(request, "owner-1")
    runtime.requests.finish.assert_not_awaited()


async def test_lease_loss_during_definition_fetch_does_not_replay_taken_over_unknown_request():
    from framework.starter_job.definitions.constants.job_error_codes import JobErrorCodes
    from framework.starter_job.exception.job_exception import JobException

    entered = asyncio.Event()
    release = asyncio.Event()
    executed = []

    class StatefulRequests:
        def __init__(self, first_request):
            self.rows = {
                first_request.request_id: {
                    "request": first_request,
                    "state": "claimed",
                    "owner": "owner-1",
                }
            }
            self.retry_calls = []
            self.finish_calls = []

        async def takeover_claim(self, new_owner):
            for row in self.rows.values():
                if row["state"] == "claimed" and row["owner"] != new_owner:
                    row["state"] = "unknown"

        async def retry(self, request, owner):
            self.retry_calls.append((request.request_id, owner))
            row = self.rows[request.request_id]
            if row["owner"] != owner or row["state"] != "claimed":
                raise JobException(JobErrorCodes.OWNER)
            row["state"] = "pending"
            row["owner"] = None

        async def finish(self, request_id, owner, state):
            self.finish_calls.append((request_id, owner, state))

    class Handler(JobHandler):
        async def execute(self, parameters, context):
            executed.append((context.request_id, context.attempt))
            return "side-effect"

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    store = StatefulRequests(request)
    runtime.requests = store

    async def slow_get_definition(job_id):
        entered.set()
        await asyncio.wait_for(release.wait(), timeout=2.0)
        return request.definition

    runtime.definitions.get_definition = AsyncMock(side_effect=slow_get_definition)

    task = asyncio.create_task(runtime._execute_request(request, lease))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        runtime.owner = False
        lease.is_valid = False
        await store.takeover_claim("owner-2")
        assert store.rows[request.request_id]["state"] == "unknown"
        release.set()
        await asyncio.wait_for(task, timeout=2.0)
    finally:
        release.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    assert not executed
    assert not recorded
    assert store.retry_calls == [(request.request_id, "owner-1")]
    assert not store.finish_calls
    assert store.rows[request.request_id]["state"] == "unknown"
    assert store.rows[request.request_id]["owner"] == "owner-1"

    # 非 OWNER 的退回存储故障仍须向上传播，不得静默吞掉。
    runtime.owner = False
    runtime.requests = SimpleNamespace(
        retry=AsyncMock(side_effect=JobException(JobErrorCodes.CONFIGURATION)),
        finish=AsyncMock(),
    )
    with pytest.raises(JobException) as caught:
        await runtime._execute_request(request, lease)
    assert caught.value.error_code is JobErrorCodes.CONFIGURATION


@pytest.mark.parametrize(
    "loss_kind,changes_dirty,owner_enabled",
    [
        ("clean_lose_owner", False, False),
        ("clean_lose_owner", True, False),
        ("local_expiry", False, False),
        ("fatal_renew_error", False, True),
    ],
)
async def test_control_loop_lease_loss_during_consume_changes_preserves_failure_state(
    loss_kind, changes_dirty, owner_enabled
):
    from contextlib import nullcontext

    from framework.starter_di.context.application_state_enum import ApplicationStateEnum

    entered = asyncio.Event()
    release = asyncio.Event()
    fatal = RuntimeError("fatal renew error")
    dispatched = []
    reconciled = []

    runtime = JobRuntime.__new__(JobRuntime)
    runtime.settings = SimpleNamespace(
        reconciliation_seconds=60.0,
        reconnect_initial_seconds=0.05,
        reconnect_max_seconds=0.1,
        reconnect_alert_after=5,
        poll_seconds=0.01,
        command_timeout_seconds=1.0,
        owner_enabled=owner_enabled,
        concurrency=1,
    )
    runtime.application = SimpleNamespace(
        state=ApplicationStateEnum.READY,
        execution=lambda: nullcontext(),
    )
    runtime.scheduler = SimpleNamespace(running=False, pause=lambda: None)
    lease = SimpleNamespace(owner_token="owner-1", is_valid=True)
    runtime.lease = lease
    runtime.owner = True
    runtime.phase = "running"
    runtime.failure = None
    runtime.recovery_attempts = 0
    runtime._stop = asyncio.Event()
    runtime._renew_task = None
    runtime.running = {}
    runtime.counts = {}
    runtime.plans = {}

    async def gated_consume_changes():
        entered.set()
        await asyncio.wait_for(release.wait(), timeout=2.0)
        return changes_dirty

    async def fake_reconcile():
        reconciled.append(True)
        runtime._require_owner()

    async def fake_dispatch():
        dispatched.append(True)
        runtime._require_owner()

    runtime.requests = SimpleNamespace(consume_changes=gated_consume_changes)
    runtime.reconcile = fake_reconcile
    runtime._dispatch = fake_dispatch

    loop_task = asyncio.create_task(runtime._loop())
    try:
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        if loss_kind == "clean_lose_owner":
            runtime._lose_owner()
        elif loss_kind == "local_expiry":
            lease.is_valid = False
        else:
            runtime._lose_owner(fatal)
        release.set()
        if loss_kind == "fatal_renew_error":
            await asyncio.wait_for(loop_task, timeout=2.0)
        else:
            await asyncio.sleep(0.05)
            runtime._stop.set()
            await asyncio.wait_for(loop_task, timeout=2.0)
    finally:
        release.set()
        runtime._stop.set()
        if not loop_task.done():
            loop_task.cancel()
            await asyncio.gather(loop_task, return_exceptions=True)

    assert not reconciled
    assert not dispatched
    assert not runtime.owner
    if loss_kind == "fatal_renew_error":
        assert runtime.failure is fatal
        assert runtime.phase == "failed"
    else:
        assert runtime.failure is None
        assert runtime.phase == "owner_lost"


async def test_control_loop_lease_loss_during_reconcile_does_not_mask_failure_or_enter_dispatch():
    from contextlib import nullcontext

    from framework.starter_di.context.application_state_enum import ApplicationStateEnum

    entered = asyncio.Event()
    release = asyncio.Event()
    fatal = RuntimeError("fatal renew during reconcile")
    dispatched = []

    runtime = JobRuntime.__new__(JobRuntime)
    runtime.settings = SimpleNamespace(
        reconciliation_seconds=60.0,
        reconnect_initial_seconds=0.05,
        reconnect_max_seconds=0.1,
        reconnect_alert_after=5,
        poll_seconds=0.01,
        command_timeout_seconds=1.0,
        owner_enabled=True,
        concurrency=1,
    )
    runtime.application = SimpleNamespace(
        state=ApplicationStateEnum.READY,
        execution=lambda: nullcontext(),
    )
    runtime.scheduler = SimpleNamespace(running=False, pause=lambda: None)
    lease = SimpleNamespace(owner_token="owner-1", is_valid=True)
    runtime.lease = lease
    runtime.owner = True
    runtime.phase = "running"
    runtime.failure = None
    runtime.recovery_attempts = 0
    runtime._stop = asyncio.Event()
    runtime._renew_task = None
    runtime.running = {}
    runtime.counts = {}
    runtime.plans = {}

    async def consume_changes():
        return True

    async def gated_reconcile():
        entered.set()
        await asyncio.wait_for(release.wait(), timeout=2.0)

    async def fake_dispatch():
        dispatched.append(True)
        runtime._require_owner()

    runtime.requests = SimpleNamespace(consume_changes=consume_changes)
    runtime.reconcile = gated_reconcile
    runtime._dispatch = fake_dispatch

    loop_task = asyncio.create_task(runtime._loop())
    try:
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        runtime._lose_owner(fatal)
        release.set()
        await asyncio.wait_for(loop_task, timeout=2.0)
    finally:
        release.set()
        runtime._stop.set()
        if not loop_task.done():
            loop_task.cancel()
            await asyncio.gather(loop_task, return_exceptions=True)

    assert not dispatched
    assert not runtime.owner
    assert runtime.failure is fatal
    assert runtime.phase == "failed"


@pytest.mark.parametrize("loss_mode", ["lose_owner", "local_expiry", "lease_replaced"])
async def test_reconcile_lease_loss_during_list_definitions_stops_without_scheduler_or_submit(
    loss_mode,
):
    from framework.starter_job.cron.cron_schedule import CronSchedule
    from framework.starter_job.definitions.constants.job_error_codes import JobErrorCodes
    from framework.starter_job.exception.job_exception import JobException

    entered = asyncio.Event()
    release = asyncio.Event()
    submitted = []
    added_jobs = []
    removed_all = []
    past = datetime.now(UTC) - timedelta(minutes=5)
    definition = _make_request().definition.model_copy(
        update={"cron": "* * * * *", "effective_at": past}
    )

    runtime = JobRuntime.__new__(JobRuntime)
    runtime.settings = SimpleNamespace(
        command_timeout_seconds=1.0,
        max_jobs=10,
        pending_limit=10,
    )
    runtime._sync_lock = asyncio.Lock()
    runtime._stop = asyncio.Event()
    runtime._renew_task = None
    runtime.owner = True
    runtime.phase = "running"
    runtime.failure = None
    lease = SimpleNamespace(owner_token="owner-1", is_valid=True)
    runtime.lease = lease
    existing_plan = definition.model_copy(update={"id": "existing"})
    runtime.plans = {"existing": existing_plan}
    runtime.registry = SimpleNamespace(validate=lambda item: CronSchedule(item.cron, "UTC"))
    runtime.scheduler = SimpleNamespace(
        running=False,
        pause=lambda: None,
        add_job=lambda *args, **kwargs: added_jobs.append(kwargs["id"]),
        get_job=lambda job_id: None,
        get_jobs=lambda: [],
        remove_job=lambda job_id: None,
        remove_all_jobs=lambda: removed_all.append(True),
    )

    async def gated_list_definitions():
        entered.set()
        await asyncio.wait_for(release.wait(), timeout=2.0)
        return (definition,)

    async def fake_checkpoint(job_id):
        return None

    async def fake_submit(request, *, pending_limit):
        submitted.append(request.definition.id)
        return True

    runtime.definitions = SimpleNamespace(list_definitions=gated_list_definitions)
    runtime.requests = SimpleNamespace(checkpoint=fake_checkpoint, submit=fake_submit)

    task = asyncio.create_task(runtime.reconcile())
    try:
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        if loss_mode == "lose_owner":
            runtime._lose_owner()
        elif loss_mode == "local_expiry":
            lease.is_valid = False
        else:
            runtime.lease = SimpleNamespace(owner_token="owner-2", is_valid=True)
        release.set()
        with pytest.raises(JobException) as caught:
            await asyncio.wait_for(task, timeout=2.0)
    finally:
        release.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    assert caught.value.error_code is JobErrorCodes.OWNER
    assert not added_jobs
    assert not submitted
    assert not removed_all
    assert runtime.plans == {"existing": existing_plan}


async def test_reconcile_and_scheduled_lease_loss_during_checkpoint_blocks_submit():
    from contextlib import nullcontext

    from framework.starter_di.context.application_state_enum import ApplicationStateEnum
    from framework.starter_job.cron.cron_schedule import CronSchedule
    from framework.starter_job.definitions.constants.job_error_codes import JobErrorCodes
    from framework.starter_job.exception.job_exception import JobException

    past = datetime.now(UTC) - timedelta(minutes=5)
    first_def = _make_request().definition.model_copy(
        update={"id": "job-a", "cron": "* * * * *", "effective_at": past}
    )
    second_def = first_def.model_copy(update={"id": "job-b"})

    # 1. 真实 reconcile 在 checkpoint 挂起期间失主：直接上抛 OWNER、零 submit、不包装成 ExceptionGroup。
    entered = asyncio.Event()
    release = asyncio.Event()
    submitted = []
    checkpoint_calls = []

    runtime = JobRuntime.__new__(JobRuntime)
    runtime.settings = SimpleNamespace(
        command_timeout_seconds=1.0,
        max_jobs=10,
        pending_limit=10,
    )
    runtime.application = SimpleNamespace(
        state=ApplicationStateEnum.READY,
        execution=lambda: nullcontext(),
    )
    runtime._sync_lock = asyncio.Lock()
    runtime._stop = asyncio.Event()
    runtime._renew_task = None
    runtime.owner = True
    runtime.phase = "running"
    runtime.failure = None
    lease = SimpleNamespace(owner_token="owner-1", is_valid=True)
    runtime.lease = lease
    runtime.plans = {}
    runtime.registry = SimpleNamespace(validate=lambda item: CronSchedule(item.cron, "UTC"))
    runtime.scheduler = SimpleNamespace(
        running=False,
        pause=lambda: None,
        add_job=lambda *args, **kwargs: None,
        get_job=lambda job_id: None,
        get_jobs=lambda: [],
        remove_job=lambda job_id: None,
        remove_all_jobs=lambda: None,
    )

    async def list_defs():
        return (first_def, second_def)

    async def gated_checkpoint(job_id):
        checkpoint_calls.append(job_id)
        entered.set()
        await asyncio.wait_for(release.wait(), timeout=2.0)
        return None

    async def fake_submit(request, *, pending_limit):
        submitted.append(request.definition.id)
        return True

    runtime.definitions = SimpleNamespace(list_definitions=list_defs)
    runtime.requests = SimpleNamespace(checkpoint=gated_checkpoint, submit=fake_submit)

    reconcile_task = asyncio.create_task(runtime.reconcile())
    try:
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        runtime._lose_owner()
        release.set()
        with pytest.raises(JobException) as caught:
            await asyncio.wait_for(reconcile_task, timeout=2.0)
    finally:
        release.set()
        if not reconcile_task.done():
            reconcile_task.cancel()
            await asyncio.gather(reconcile_task, return_exceptions=True)

    assert caught.value.error_code is JobErrorCodes.OWNER
    assert checkpoint_calls == ["job-a"]
    assert not submitted
    assert runtime.plans == {}

    # 2. _scheduled 在 checkpoint 挂起期间本地租约失效：安全退出不向调度器泄 OWNER、零 submit 且清 owner。
    entered.clear()
    release.clear()
    checkpoint_calls.clear()
    lease2 = SimpleNamespace(owner_token="owner-2", is_valid=True)
    runtime.lease = lease2
    runtime.owner = True
    runtime.phase = "running"
    runtime.plans = {"job-a": first_def}

    sched_task = asyncio.create_task(runtime._scheduled("job-a"))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        lease2.is_valid = False
        release.set()
        await asyncio.wait_for(sched_task, timeout=2.0)
    finally:
        release.set()
        if not sched_task.done():
            sched_task.cancel()
            await asyncio.gather(sched_task, return_exceptions=True)

    assert checkpoint_calls == ["job-a"]
    assert not submitted
    assert not runtime.owner
    assert runtime.phase == "owner_lost"
    assert runtime.failure is None


async def test_loop_reconcile_non_retryable_error_after_clean_lease_loss_does_not_fail_loop():
    from contextlib import nullcontext

    from framework.starter_di.context.application_state_enum import ApplicationStateEnum

    entered = asyncio.Event()
    release = asyncio.Event()
    recovered = asyncio.Event()

    runtime = JobRuntime.__new__(JobRuntime)
    runtime.settings = SimpleNamespace(
        reconciliation_seconds=60.0,
        reconnect_initial_seconds=0.02,
        reconnect_max_seconds=0.05,
        reconnect_alert_after=5,
        poll_seconds=0.01,
        command_timeout_seconds=1.0,
        max_jobs=10,
        pending_limit=10,
        owner_enabled=True,
        concurrency=1,
    )
    runtime.application = SimpleNamespace(
        state=ApplicationStateEnum.READY,
        execution=lambda: nullcontext(),
    )
    runtime._sync_lock = asyncio.Lock()
    runtime._stop = asyncio.Event()
    runtime._renew_task = None
    runtime.running = {}
    runtime.counts = {}
    runtime.plans = {}
    runtime.owner = True
    runtime.phase = "running"
    runtime.failure = None
    runtime.recovery_attempts = 0
    runtime.lease = SimpleNamespace(owner_token="owner-1", is_valid=True)
    runtime.scheduler = SimpleNamespace(
        running=False,
        pause=lambda: None,
        remove_all_jobs=lambda: None,
    )

    async def consume_changes():
        return True

    async def broken_list_definitions():
        entered.set()
        await asyncio.wait_for(release.wait(), timeout=2.0)
        raise ValueError("definition read failed after clean lease loss")

    async def fake_recover_owner():
        recovered.set()
        runtime._stop.set()

    runtime.definitions = SimpleNamespace(list_definitions=broken_list_definitions)
    runtime.requests = SimpleNamespace(consume_changes=consume_changes)
    runtime._recover_owner = fake_recover_owner

    loop_task = asyncio.create_task(runtime._loop())
    try:
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        runtime._lose_owner()
        release.set()
        await asyncio.wait_for(recovered.wait(), timeout=2.0)
        await asyncio.wait_for(loop_task, timeout=2.0)
    finally:
        release.set()
        runtime._stop.set()
        if not loop_task.done():
            loop_task.cancel()
            await asyncio.gather(loop_task, return_exceptions=True)

    assert recovered.is_set()
    assert runtime.failure is None
    assert runtime.phase != "failed"


@pytest.mark.parametrize(
    "prior_phase,prior_kind,task_error_kind",
    [
        ("failed", "fatal", "timeout"),
        ("owner_lost", "fatal", "owner"),
        ("owner_lost", "clean", "owner"),
    ],
)
async def test_completed_after_loss_or_fatal_failure_never_overwrites_failure_or_phase(
    prior_phase, prior_kind, task_error_kind
):
    from framework.starter_job.definitions.constants.job_error_codes import JobErrorCodes
    from framework.starter_job.exception.job_exception import JobException

    fatal = RuntimeError("prior fatal renew error")
    lease = SimpleNamespace(owner_token="owner-1", is_valid=False)
    runtime = JobRuntime.__new__(JobRuntime)
    runtime.owner = False
    runtime.phase = prior_phase
    runtime.failure = fatal if prior_kind == "fatal" else None
    runtime.lease = lease
    runtime._renew_task = None
    runtime.scheduler = SimpleNamespace(running=False, pause=lambda: None)
    runtime.counts = {"job-1": 1}

    async def fail_task():
        if task_error_kind == "timeout":
            raise TimeoutError("inflight db timeout")
        raise JobException(JobErrorCodes.OWNER)

    task = asyncio.create_task(fail_task())
    await asyncio.gather(task, return_exceptions=True)
    runtime.running = {"req-1": ("job-1", task)}

    runtime._completed("req-1", task, lease)

    assert runtime.phase == prior_phase
    if prior_kind == "fatal":
        assert runtime.failure is fatal
    else:
        assert runtime.failure is None
    assert not runtime.running
    assert not runtime.counts


@pytest.mark.parametrize("interleave_stage", ["consume_timeout", "recover_owner_error"])
async def test_loop_fatal_renew_failure_not_masked_by_concurrent_retryable_loop_or_recover_error(
    interleave_stage,
):
    from contextlib import nullcontext

    from framework.starter_di.context.application_state_enum import ApplicationStateEnum
    from framework.starter_job.definitions.constants.job_error_codes import JobErrorCodes
    from framework.starter_job.exception.job_exception import JobException

    entered = asyncio.Event()
    release = asyncio.Event()
    fatal = RuntimeError("fatal renew bug")
    recover_calls = []

    runtime = JobRuntime.__new__(JobRuntime)
    runtime.settings = SimpleNamespace(
        reconciliation_seconds=60.0,
        reconnect_initial_seconds=0.02,
        reconnect_max_seconds=0.05,
        reconnect_alert_after=5,
        poll_seconds=0.01,
        command_timeout_seconds=1.0,
        owner_enabled=True,
        concurrency=1,
    )
    runtime.application = SimpleNamespace(
        state=ApplicationStateEnum.READY,
        execution=lambda: nullcontext(),
    )
    runtime.scheduler = SimpleNamespace(running=False, pause=lambda: None)
    runtime.lease = SimpleNamespace(owner_token="owner-1", is_valid=True)
    runtime.owner = interleave_stage == "consume_timeout"
    runtime.phase = "running" if runtime.owner else "owner_lost"
    runtime.failure = None
    runtime.recovery_attempts = 0
    runtime._stop = asyncio.Event()
    runtime._renew_task = None
    runtime.running = {}
    runtime.counts = {}
    runtime.plans = {}

    async def gated_consume_changes():
        entered.set()
        await asyncio.wait_for(release.wait(), timeout=2.0)
        raise TimeoutError("db timeout while renew died fatally")

    async def fake_recover_owner():
        recover_calls.append(True)
        if interleave_stage == "recover_owner_error":
            runtime.owner = True
            entered.set()
            await asyncio.wait_for(release.wait(), timeout=2.0)
            raise JobException(JobErrorCodes.OWNER)

    runtime.requests = SimpleNamespace(consume_changes=gated_consume_changes)
    runtime._recover_owner = fake_recover_owner

    loop_task = asyncio.create_task(runtime._loop())
    try:
        await asyncio.wait_for(entered.wait(), timeout=2.0)
        runtime._lose_owner(fatal)
        release.set()
        await asyncio.wait_for(loop_task, timeout=2.0)
    finally:
        release.set()
        runtime._stop.set()
        if not loop_task.done():
            loop_task.cancel()
            await asyncio.gather(loop_task, return_exceptions=True)

    assert runtime.failure is fatal
    assert runtime.phase == "failed"
    assert not runtime.owner
    if interleave_stage == "consume_timeout":
        assert not recover_calls
    else:
        assert len(recover_calls) == 1


async def test_dispatch_over_instance_limit_owner_error_clears_owner_without_polluting_failure():
    from framework.starter_di.context.application_state_enum import ApplicationStateEnum
    from framework.starter_job.definitions.constants.job_error_codes import JobErrorCodes
    from framework.starter_job.exception.job_exception import JobException

    request = _make_request()
    claim_calls = []

    async def fake_claim(owner, *, exclude_jobs, now):
        claim_calls.append(owner)
        return request

    async def fake_retry(req, owner):
        raise JobException(JobErrorCodes.OWNER)

    runtime = JobRuntime.__new__(JobRuntime)
    runtime.settings = SimpleNamespace(command_timeout_seconds=1.0, concurrency=2)
    runtime.application = SimpleNamespace(state=ApplicationStateEnum.READY)
    runtime._stop = asyncio.Event()
    runtime._renew_task = None
    runtime.scheduler = SimpleNamespace(running=False, pause=lambda: None)
    runtime.owner = True
    runtime.phase = "running"
    runtime.failure = None
    runtime.lease = SimpleNamespace(owner_token="owner-1", is_valid=True)
    runtime.plans = {request.definition.id: request.definition}
    runtime.running = {}
    runtime.counts = {request.definition.id: request.definition.max_instances}
    runtime.requests = SimpleNamespace(claim=fake_claim, retry=fake_retry)

    await runtime._dispatch()
    assert not runtime.owner
    assert runtime.phase == "owner_lost"
    assert runtime.failure is None
    assert claim_calls == ["owner-1"]

    # 再次调度不得再发 claim。
    await runtime._dispatch()
    assert claim_calls == ["owner-1"]


async def test_recover_owner_keeps_fatal_failure_from_old_renew_ending_during_cancel():
    from contextlib import nullcontext

    from framework.starter_di.context.application_state_enum import ApplicationStateEnum

    renew_entered = asyncio.Event()
    renew_release = asyncio.Event()
    fatal = RuntimeError("fatal renew error at cancel boundary")
    acquire_calls = []

    async def renew_fails_fatally_when_cancelled():
        renew_entered.set()
        try:
            await asyncio.wait_for(renew_release.wait(), timeout=2.0)
        except asyncio.CancelledError:
            raise fatal from None
        return True

    old_lease = SimpleNamespace(
        owner_token="owner-1",
        is_valid=False,
        release_required=False,
        renew=renew_fails_fatally_when_cancelled,
    )

    async def acquire_false():
        acquire_calls.append(True)
        return False

    runtime = JobRuntime.__new__(JobRuntime)
    runtime.settings = SimpleNamespace(
        owner_renew_seconds=0.001,
        reconciliation_seconds=60.0,
        reconnect_initial_seconds=0.02,
        reconnect_max_seconds=0.05,
        reconnect_alert_after=5,
        poll_seconds=0.01,
        command_timeout_seconds=1.0,
        owner_enabled=True,
        concurrency=1,
    )
    runtime.application = SimpleNamespace(
        state=ApplicationStateEnum.READY,
        execution=lambda: nullcontext(),
    )
    runtime.scheduler = SimpleNamespace(running=False, pause=lambda: None)
    runtime._stop = asyncio.Event()
    runtime._renew_stop = asyncio.Event()
    runtime.owner = False
    runtime.phase = "owner_lost"
    runtime.failure = None
    runtime.recovery_attempts = 0
    runtime.lease = old_lease
    runtime._new_lease = lambda: SimpleNamespace(
        owner_token="owner-2", is_valid=False, release_required=False, acquire=acquire_false
    )
    runtime._renew_task = asyncio.create_task(runtime._renew(old_lease))
    try:
        await asyncio.wait_for(renew_entered.wait(), timeout=2.0)
        await asyncio.wait_for(runtime._recover_owner(), timeout=2.0)
    finally:
        renew_release.set()
        if runtime._renew_task is not None and not runtime._renew_task.done():
            runtime._renew_task.cancel()
            await asyncio.gather(runtime._renew_task, return_exceptions=True)

    assert runtime.failure is fatal
    assert not runtime.owner
    assert not acquire_calls
    assert runtime.lease is old_lease

    await asyncio.wait_for(runtime._loop(), timeout=2.0)
    assert runtime.phase == "failed"
    assert runtime.failure is fatal
    assert not acquire_calls


def _make_job_database_error(outcome, *, retryable=False, committed=None, after_commit=False):
    if after_commit:
        return AfterCommitException(cause=RuntimeError("after commit failed"))
    error = DatabaseException(DatabaseErrorCodes.CONNECTION_FAILED)
    if outcome is not None:
        error.set_outcome(outcome)
    if outcome not in {TransactionOutcome.COMMITTED, TransactionOutcome.UNKNOWN}:
        error.retryable = retryable
    if committed is not None:
        error.committed = committed
    return error


def _make_non_enum_job_database_error():
    error = DatabaseException(DatabaseErrorCodes.CONNECTION_FAILED)
    error.outcome = "rolled_back"
    error.retryable = True
    return error


def _wrap_job_error(cause):
    outer = RuntimeError("wrapped database failure")
    outer.__cause__ = cause
    return outer


def _rollback_with_unresolved_cause():
    error = RuntimeError("unresolved operation")
    error.__cause__ = error
    rollback = _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=True)
    return ExceptionGroup("independent operations", [rollback, error])


@pytest.mark.parametrize(
    (
        "error_factory",
        "expected_state",
        "expect_retry",
        "expect_on_error",
    ),
    [
        pytest.param(
            lambda: _make_job_database_error(None, retryable=False),
            JobState.UNKNOWN,
            False,
            False,
            id="missing_outcome_non_retryable",
        ),
        pytest.param(
            lambda: _make_job_database_error(None, retryable=True),
            JobState.UNKNOWN,
            False,
            False,
            id="missing_outcome_retryable",
        ),
        pytest.param(
            lambda: _make_job_database_error(TransactionOutcome.NOT_EXECUTED, retryable=False),
            JobState.FAILED,
            False,
            True,
            id="not_executed_non_retryable",
        ),
        pytest.param(
            lambda: _make_job_database_error(TransactionOutcome.NOT_EXECUTED, retryable=True),
            JobState.FAILED,
            True,
            True,
            id="not_executed_retryable",
        ),
        pytest.param(
            lambda: _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=False),
            JobState.FAILED,
            False,
            True,
            id="rolled_back_non_retryable",
        ),
        pytest.param(
            lambda: _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=True),
            JobState.FAILED,
            True,
            True,
            id="rolled_back_retryable",
        ),
        pytest.param(
            lambda: _make_job_database_error(TransactionOutcome.COMMITTED),
            JobState.UNKNOWN,
            False,
            False,
            id="committed",
        ),
        pytest.param(
            lambda: _make_job_database_error(TransactionOutcome.COMMITTED, after_commit=True),
            JobState.UNKNOWN,
            False,
            False,
            id="after_commit",
        ),
        pytest.param(
            lambda: _make_job_database_error(TransactionOutcome.UNKNOWN),
            JobState.UNKNOWN,
            False,
            False,
            id="unknown",
        ),
        pytest.param(
            lambda: _make_job_database_error(
                TransactionOutcome.ROLLED_BACK, retryable=True, committed=True
            ),
            JobState.UNKNOWN,
            False,
            False,
            id="contradictory_committed_rolled_back",
        ),
        pytest.param(
            lambda: _make_non_enum_job_database_error(),
            JobState.UNKNOWN,
            False,
            False,
            id="non_enum_outcome_string",
        ),
        pytest.param(
            lambda: _wrap_job_error(_make_job_database_error(None, retryable=True)),
            JobState.UNKNOWN,
            False,
            False,
            id="wrapped_missing_outcome",
        ),
        pytest.param(
            lambda: _wrap_job_error(
                _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=False)
            ),
            JobState.FAILED,
            False,
            True,
            id="wrapped_rolled_back_non_retryable",
        ),
        pytest.param(
            lambda: ExceptionGroup(
                "conflicting_outcomes",
                [
                    _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=True),
                    _make_job_database_error(TransactionOutcome.COMMITTED),
                ],
            ),
            JobState.UNKNOWN,
            False,
            False,
            id="contradictory_group",
        ),
        pytest.param(
            lambda: ExceptionGroup(
                "mixed effects",
                [
                    _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=True),
                    ExceptionGroup("other operation", [ValueError("no result")]),
                ],
            ),
            JobState.UNKNOWN,
            False,
            False,
            id="rollback_and_unclassified_branch",
        ),
        pytest.param(
            _rollback_with_unresolved_cause,
            JobState.UNKNOWN,
            False,
            False,
            id="rollback_and_unresolved_cause",
        ),
        pytest.param(
            lambda: ExceptionGroup(
                "mixed effects",
                [
                    RuntimeError("no result"),
                    _make_job_database_error(TransactionOutcome.NOT_EXECUTED),
                ],
            ),
            JobState.UNKNOWN,
            False,
            False,
            id="unclassified_branch_and_non_retryable_database_failure",
        ),
        pytest.param(
            lambda: ExceptionGroup(
                "mixed_retryability",
                [
                    _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=True),
                    _make_job_database_error(TransactionOutcome.NOT_EXECUTED, retryable=False),
                ],
            ),
            JobState.FAILED,
            False,
            True,
            id="mixed_uncommitted_non_retryable",
        ),
        pytest.param(
            lambda: JobException(JobErrorCodes.CAPACITY),
            JobState.FAILED,
            True,
            True,
            id="submission_refused_before_acceptance",
        ),
        pytest.param(
            lambda: ConnectionResetError("peer reset after write"),
            JobState.UNKNOWN,
            False,
            False,
            id="connection_error",
        ),
        pytest.param(
            lambda: ExceptionGroup("batch", [ValueError("ok"), DatabaseException()]),
            JobState.UNKNOWN,
            False,
            False,
            id="group_with_missing_outcome_db_error",
        ),
    ],
)
async def test_database_outcome_settlement_matrix_and_retry_gating(
    error_factory,
    expected_state,
    expect_retry,
    expect_on_error,
):
    error = error_factory()
    on_error_calls = []
    calls = []

    class Handler(JobHandler):
        async def execute(self, parameters, context):
            calls.append(context.attempt)
            raise error

        async def on_error(self, err, context):
            on_error_calls.append(err)
            return await super().on_error(err, context)

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition

    await asyncio.wait_for(runtime._execute_request(request, lease), timeout=2)

    assert calls == [request.attempt]
    assert len(recorded) == 1
    assert recorded[0].state is expected_state
    assert bool(on_error_calls) is expect_on_error
    assert runtime.owner is True
    assert runtime.lease is lease
    assert lease.is_valid is True
    if expect_retry:
        runtime.requests.retry.assert_awaited_once()
        retry_request, retry_owner = runtime.requests.retry.await_args.args
        assert retry_request.attempt == request.attempt + 1
        assert retry_owner == lease.owner_token
        runtime.requests.finish.assert_not_awaited()
    else:
        runtime.requests.retry.assert_not_awaited()
        runtime.requests.finish.assert_awaited_once_with(
            request.request_id, lease.owner_token, expected_state
        )


@pytest.mark.parametrize("sync", [False, True])
@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("after write"),
        ValueError("after write"),
        ExceptionGroup("batch", [ValueError()]),
    ],
)
async def test_unclassified_error_after_write_finishes_unknown_even_with_failure_hook(sync, error):
    writes = []

    def write(parameters, context):
        writes.append(context.request_id)
        raise error

    async def async_write(parameters, context):
        write(parameters, context)

    class Handler(JobHandler):
        execute = staticmethod(write if sync else async_write)
        on_error = AsyncMock(return_value=JobState.FAILED)

    request = _make_request()
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition
    await asyncio.wait_for(runtime._execute_request(request, lease), timeout=3)

    assert writes == [request.request_id]
    assert [row.state for row in recorded] == [JobState.UNKNOWN]
    Handler.on_error.assert_not_awaited()
    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.UNKNOWN
    )
    assert runtime.owner and runtime.lease is lease and lease.is_valid


@pytest.mark.parametrize("error", [RuntimeError(), None])
def test_failure_without_execution_evidence_cannot_be_requeued(error):
    assert classify_job_failure(error, execute_entered=True) == (JobState.UNKNOWN, False)


async def test_pre_execute_skip_finishes_without_execution_or_retry():
    class Handler(JobHandler):
        execute = AsyncMock()
        pre_execute = AsyncMock(return_value=False)

    request = _make_request()
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition
    await asyncio.wait_for(runtime._execute_request(request, lease), timeout=2)

    Handler.execute.assert_not_awaited()
    assert [row.state for row in recorded] == [JobState.SKIPPED]
    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.SKIPPED
    )
    assert runtime.owner and runtime.lease is lease and lease.is_valid


@pytest.mark.parametrize("phase", ["security", "pre_execute"])
async def test_failure_before_execute_keeps_unexecuted_retry_and_lease(phase):
    class Handler(JobHandler):
        execute = AsyncMock()
        pre_execute = AsyncMock(side_effect=RuntimeError("not started"))

    request = _make_request()
    runtime, invoker, lease, recorded = _make_runtime_and_invoker(Handler())
    if phase == "security":
        invoker.security.run_workload.side_effect = RuntimeError("not started")
    runtime.definitions.get_definition.return_value = request.definition
    await asyncio.wait_for(runtime._execute_request(request, lease), timeout=2)

    Handler.execute.assert_not_awaited()
    assert [row.state for row in recorded] == [JobState.FAILED]
    runtime.requests.finish.assert_not_awaited()
    runtime.requests.retry.assert_awaited_once()
    retry, owner = runtime.requests.retry.await_args.args
    assert (retry.request_id, retry.attempt, owner) == (
        request.request_id,
        request.attempt + 1,
        lease.owner_token,
    )
    assert runtime.owner and runtime.lease is lease and lease.is_valid


@pytest.mark.parametrize(
    "block_reason",
    ["lease_invalid", "owner_false", "lease_replaced", "not_accepting", "budget_exhausted"],
)
async def test_retryable_uncommitted_database_error_respects_lease_owner_and_retry_budget(
    block_reason,
):
    class Handler(JobHandler):
        async def execute(self, parameters, context):
            if block_reason == "lease_invalid":
                lease.is_valid = False
            elif block_reason == "owner_false":
                runtime.owner = False
            elif block_reason == "lease_replaced":
                runtime.lease = SimpleNamespace(owner_token="owner-2", is_valid=True)
            elif block_reason == "not_accepting":
                runtime.accepting = False
            raise _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=True)

    request = _make_request(max_retries=0 if block_reason == "budget_exhausted" else 2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition

    await runtime._execute_request(request, lease)

    assert len(recorded) == 1
    assert recorded[0].state is JobState.FAILED
    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.FAILED
    )


async def test_non_retryable_uncommitted_error_finishes_failed_and_honors_stop_after_failure():
    class Handler(JobHandler):
        async def execute(self, parameters, context):
            raise _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=False)

    request = _make_request(max_retries=2, stop_after_failure=True)
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition

    await runtime._execute_request(request, lease)

    assert recorded[0].state is JobState.FAILED
    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.FAILED
    )
    runtime.definitions.stop_definition.assert_awaited_once_with(
        request.definition.id, request.definition.revision
    )


@pytest.mark.parametrize(
    ("error", "expected_state"),
    [
        (_make_job_database_error(None, retryable=False), JobState.UNKNOWN),
        (_make_job_database_error(None, retryable=True), JobState.UNKNOWN),
        (_make_job_database_error(TransactionOutcome.COMMITTED), JobState.UNKNOWN),
        (
            _make_job_database_error(TransactionOutcome.COMMITTED, after_commit=True),
            JobState.UNKNOWN,
        ),
        (_make_job_database_error(TransactionOutcome.UNKNOWN), JobState.UNKNOWN),
        (
            _make_job_database_error(
                TransactionOutcome.ROLLED_BACK, retryable=True, committed=True
            ),
            JobState.UNKNOWN,
        ),
        (ConnectionResetError("reset"), JobState.UNKNOWN),
        (
            _make_job_database_error(TransactionOutcome.NOT_EXECUTED, retryable=False),
            JobState.FAILED,
        ),
        (
            _make_job_database_error(TransactionOutcome.NOT_EXECUTED, retryable=True),
            JobState.FAILED,
        ),
        (
            _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=False),
            JobState.FAILED,
        ),
        (_make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=True), JobState.FAILED),
        (ValueError("business failure"), JobState.FAILED),
    ],
)
async def test_default_job_handler_on_error_classifies_transaction_outcomes(error, expected_state):
    class ConcreteHandler(JobHandler):
        async def execute(self, parameters, context):
            return None

    state = await ConcreteHandler().on_error(error, SimpleNamespace())
    assert state is expected_state


@pytest.mark.parametrize(
    ("error_factory", "expected_state", "expect_retry"),
    [
        (lambda: _make_job_database_error(None, retryable=True), JobState.UNKNOWN, False),
        (
            lambda: _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=False),
            JobState.FAILED,
            False,
        ),
        (
            lambda: _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=True),
            JobState.FAILED,
            True,
        ),
    ],
)
async def test_sync_job_handler_database_outcomes_follow_same_settlement_table(
    error_factory, expected_state, expect_retry
):
    error = error_factory()

    class SyncHandler(JobHandler):
        def execute(self, parameters, context):
            raise error

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(SyncHandler())
    runtime.definitions.get_definition.return_value = request.definition

    await asyncio.wait_for(runtime._execute_request(request, lease), timeout=5.0)

    assert recorded[0].state is expected_state
    if expect_retry:
        runtime.requests.retry.assert_awaited_once()
        runtime.requests.finish.assert_not_awaited()
    else:
        runtime.requests.retry.assert_not_awaited()
        runtime.requests.finish.assert_awaited_once_with(
            request.request_id, lease.owner_token, expected_state
        )


async def test_observation_failure_does_not_change_confirmed_rollback():
    class Handler(JobHandler):
        async def execute(self, parameters, context):
            raise _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=True)

        async def on_error(self, err, context):
            raise RuntimeError("metrics failed")

    request = _make_request()
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition
    await asyncio.wait_for(runtime._execute_request(request, lease), timeout=2)

    assert [row.state for row in recorded] == [JobState.FAILED]
    assert runtime.observation_failures == 1
    runtime.requests.retry.assert_awaited_once()
    runtime.requests.finish.assert_not_awaited()


@pytest.mark.parametrize(
    "hook_error",
    [
        _make_job_database_error(None, retryable=True),
        ConnectionResetError("hook reset"),
    ],
)
async def test_on_error_missing_outcome_or_connection_error_escalates_to_unknown(hook_error):
    class Handler(JobHandler):
        async def execute(self, parameters, context):
            raise _make_job_database_error(TransactionOutcome.ROLLED_BACK, retryable=True)

        async def on_error(self, err, context):
            raise hook_error

    request = _make_request(max_retries=2)
    runtime, _, lease, recorded = _make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition

    await runtime._execute_request(request, lease)

    assert recorded[0].state is JobState.UNKNOWN
    runtime.requests.retry.assert_not_awaited()
    runtime.requests.finish.assert_awaited_once_with(
        request.request_id, lease.owner_token, JobState.UNKNOWN
    )

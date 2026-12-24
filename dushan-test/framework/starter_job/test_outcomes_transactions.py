import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from framework.starter_job.definitions.enums.job_trigger_kind import JobTriggerKind
from framework.starter_job.model.job_request import JobRequest

from .test_runtime import wait_state


async def test_transaction_rollback_does_not_publish_definition(job_case):
    case = job_case
    with case.app.state.application_context.execution():
        with pytest.raises(RuntimeError):
            async with case.app.state.database.transaction():
                await case.service.save(case.definition())
                raise RuntimeError("rollback")
        assert await case.runtime.definitions.get_definition("job") is None
    assert not case.runtime.scheduler.get_jobs()


async def test_observation_failure_does_not_change_success(job_case):
    case = job_case
    case.probe.record_failure = True
    with case.app.state.application_context.execution():
        await case.service.save(case.definition())
        request = await case.service.trigger("job")
    await wait_state(case, request, "succeeded")
    assert case.runtime.observation_failures == 1


async def test_async_timeout_and_failure_stop_policy(job_case):
    case = job_case
    with case.app.state.application_context.execution():
        await case.service.save(case.definition(parameters={"mode": "wait"}, timeout_seconds=0.03))
        request = await case.service.trigger("job")
    await wait_state(case, request, "timed_out")
    with case.app.state.application_context.execution():
        await case.service.save(
            case.definition(parameters={"mode": "fail"}, stop_after_failure=True)
        )
        request = await case.service.trigger("job")
    await wait_state(case, request, "unknown")
    async with asyncio.timeout(3):
        while True:
            with case.app.state.application_context.execution():
                definition = await case.runtime.definitions.get_definition("job")
            if not definition.enabled:
                break
            await asyncio.sleep(0.01)


async def test_sync_thread_timeout_holds_resources_until_real_exit(job_case):
    case = job_case
    with case.app.state.application_context.execution():
        await case.service.save(case.definition(handler_key="blocking", timeout_seconds=0.03))
        request = await case.service.trigger("job")
    async with asyncio.timeout(3):
        while not case.probe.thread_entered.is_set():
            await asyncio.sleep(0.005)
    assert case.runtime.invoker.running_threads == 1
    async with asyncio.timeout(3):
        while not case.runtime.invoker.timed_out_threads:
            await asyncio.sleep(0.005)
    closing = asyncio.create_task(case.runtime.close())
    await asyncio.sleep(0)
    assert not closing.done()
    closing.cancel()
    with pytest.raises(asyncio.CancelledError):
        await closing
    closing = asyncio.create_task(case.runtime.close())
    await asyncio.sleep(0)
    assert not closing.done()
    case.probe.thread_release.set()
    await asyncio.wait_for(closing, 3)
    assert case.runtime.invoker.running_threads == 0
    async with case.engine.connect() as connection:
        state = await connection.scalar(
            select(case.module.RequestRow.state).where(
                case.module.RequestRow.request_key == request
            )
        )
    assert state == "unknown"


async def test_misfire_grace_and_stale_snapshot_are_skipped(job_case):
    case = job_case
    definition = case.definition()
    now = datetime.now(UTC)
    with case.app.state.application_context.execution():
        await case.service.save(definition)
        old = JobRequest(
            request_id="old-occurrence",
            definition=definition,
            trigger=JobTriggerKind.SCHEDULED,
            scheduled_at=now - timedelta(seconds=120),
            ready_at=now,
            attempt=1,
        )
        await case.runtime.requests.submit(old, pending_limit=10)
    await wait_state(case, old.request_id, "skipped")
    assert not case.probe.runs


class _ScopedCommitReplyLoss:
    """仅对登记的业务事务专属会话注入提交回包丢失，不干扰后台并发循环事务。"""

    def __init__(self, original_commit):
        self._original_commit = original_commit
        self._target_sessions: set[int] = set()

    def arm(self, session) -> None:
        self._target_sessions.add(id(session))

    def __get__(self, instance, owner=None):
        if instance is None:
            return self

        async def commit():
            return await self(instance)

        return commit

    async def __call__(self, session):
        if id(session) in self._target_sessions:
            self._target_sessions.remove(id(session))
            await self._original_commit(session)
            from sqlalchemy.exc import DBAPIError

            raw = Exception("simulated commit reply loss")
            raw.sqlstate = "08006"
            raise DBAPIError("COMMIT", {}, raw)
        return await self._original_commit(session)


async def test_commit_unknown_post_cleanup_and_cancel_execute_at_most_once(job_case, monkeypatch):
    from framework.starter_database.session.managed_async_session import ManagedAsyncSession

    case = job_case
    original_execute = case.module.Controlled.execute
    commit_fault = _ScopedCommitReplyLoss(ManagedAsyncSession.commit)

    async def execute_with_commit_unknown(self, parameters, context):
        if parameters.mode == "commit_unknown":
            self.probe.runs.append((context.request_id, context.attempt))
            async with case.app.state.database.transaction() as session:
                commit_fault.arm(session)
            return "committed"
        return await original_execute(self, parameters, context)

    monkeypatch.setattr(ManagedAsyncSession, "commit", commit_fault)
    monkeypatch.setattr(case.module.Controlled, "execute", execute_with_commit_unknown)

    # 1. 真实事务提交回包丢失经 TransactionManager 译为 UNKNOWN，不得重试，且终态记录可查。
    with case.app.state.application_context.execution():
        await case.service.save(
            case.definition(parameters={"mode": "commit_unknown"}, max_retries=2)
        )
        unknown_req = await case.service.trigger("job")
    await wait_state(case, unknown_req, "unknown")
    assert [row for row in case.probe.runs if row[0] == unknown_req] == [(unknown_req, 1)]
    async with case.engine.connect() as connection:
        records = (await connection.scalars(select(case.module.RecordRow.spec))).all()
    assert any(item["request_id"] == unknown_req and item["state"] == "unknown" for item in records)

    # 2. 业务成功后的监控退出清理失败保持 succeeded，不触发重试。
    original_span = case.runtime.invoker.monitor.span

    class _FailingExitSpan:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            raise RuntimeError("post-business span exit error")

    monkeypatch.setattr(
        case.runtime.invoker.monitor, "span", lambda *args, **kwargs: _FailingExitSpan()
    )
    try:
        with case.app.state.application_context.execution():
            await case.service.save(case.definition(parameters={"mode": "success"}, max_retries=2))
            cleanup_req = await case.service.trigger("job")
        await wait_state(case, cleanup_req, "succeeded")
        assert [row for row in case.probe.runs if row[0] == cleanup_req] == [(cleanup_req, 1)]
        assert case.runtime.observation_failures >= 1
    finally:
        monkeypatch.setattr(case.runtime.invoker.monitor, "span", original_span)

    # 3. 执行中取消记 unknown 且不重排，RequestRow 与 RecordRow 均可查。
    case.probe.entered.clear()
    case.probe.release.clear()
    with case.app.state.application_context.execution():
        await case.service.save(case.definition(parameters={"mode": "wait"}, max_retries=2))
        cancel_req = await case.service.trigger("job")
    await asyncio.wait_for(case.probe.entered.wait(), 5)
    await case.runtime.close()
    assert [row for row in case.probe.runs if row[0] == cancel_req] == [(cancel_req, 1)]
    async with case.engine.connect() as connection:
        state = await connection.scalar(
            select(case.module.RequestRow.state).where(
                case.module.RequestRow.request_key == cancel_req
            )
        )
        records = (await connection.scalars(select(case.module.RecordRow.spec))).all()
    assert state == "unknown"
    assert any(item["request_id"] == cancel_req and item["state"] == "unknown" for item in records)

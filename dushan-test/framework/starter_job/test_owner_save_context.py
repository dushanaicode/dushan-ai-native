import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED
from sqlalchemy import select

from framework.starter_cache.core.redis_client_factory import RedisClientFactory
from framework.starter_job.core.job_runtime import JobRuntime


@pytest.fixture
def job_cache_config(monkeypatch):
    def lease_reply(script, num_keys, key, owner, *args):
        if "PEXPIRE" in script:
            return 1
        assert "cache_lock_release" in script
        return args[0]

    redis = SimpleNamespace(
        ping=AsyncMock(return_value=True),
        set=AsyncMock(return_value=True),
        eval=AsyncMock(side_effect=lease_reply),
        aclose=AsyncMock(),
    )
    monkeypatch.setattr(RedisClientFactory, "create_client", staticmethod(lambda pool: redis))
    return {"enabled": True}


@pytest.fixture(autouse=True)
def pause_owner_poll(monkeypatch):
    # 后台轮询也能补交和认领请求，本例只观察定时回调写入的 pending 行。
    monkeypatch.setattr(JobRuntime, "_loop", lambda runtime: runtime._stop.wait())


@pytest.mark.parametrize("job_target", [{"name": "sqlite", "url": None}], ids=["sqlite"])
async def test_owner_save_schedules_request_after_commit(job_case, monkeypatch):
    assert job_case.runtime.owner
    scheduler = job_case.runtime.scheduler
    completed = asyncio.get_running_loop().create_future()
    scheduler.add_listener(completed.set_result, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR)

    due = datetime(2026, 1, 1, 12, tzinfo=UTC)
    before_due = due - timedelta(milliseconds=10)
    clock = Mock(wraps=datetime)
    clock.now.return_value = before_due
    monkeypatch.setattr("apscheduler.schedulers.base.datetime", clock)
    monkeypatch.setattr("framework.starter_job.core.job_runtime.datetime", clock)

    plan = job_case.definition(cron="* * * * *", effective_at=before_due)
    with job_case.app.state.application_context.execution():
        async with job_case.service.database.transaction():
            await job_case.service.save(plan)
            assert scheduler.get_job(plan.id) is None
    assert scheduler.get_job(plan.id).next_run_time == due

    clock.now.return_value = due
    event = await asyncio.wait_for(completed, timeout=5)
    if event.exception is not None:
        raise event.exception
    assert (event.job_id, event.scheduled_run_time) == (plan.id, due)

    row = job_case.module.RequestRow
    async with job_case.engine.connect() as connection:
        query = select(row.state, row.spec).where(row.job_key == plan.id)
        state, spec = (await connection.execute(query)).one()
    assert state == "pending"
    assert spec["trigger"] == "scheduled"
    assert datetime.fromisoformat(spec["scheduled_at"]) == due

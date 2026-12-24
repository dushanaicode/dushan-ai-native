import json
from datetime import timezone
from typing import override

from sqlalchemy import func, select, update

from framework.starter_database.public import (
    SessionProvider,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_job.public import (
    JobErrorCodes,
    JobException,
    JobRequest,
    JobTriggerKind,
)
from module_infra.dal.dataobject.job.job_request_do import JobRequestDO
from module_infra.dal.dataobject.job.job_schedule_do import JobScheduleDO
from module_infra.dal.dataobject.job.job_signal_do import JobSignalDO
from module_infra.service.job.job_request_service import JobRequestService


@service(interface=JobRequestService)
class JobRequestServiceImpl(JobRequestService):
    """以数据库保存调度请求、调度游标与变更版本。"""

    database: SessionProvider = Inject()

    def __init__(self):
        self.seen_revision = -1

    @staticmethod
    def utc(value):
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    @override
    async def submit(self, request, *, pending_limit):
        async with self.database.transaction() as session:
            await session.execute(select(JobSignalDO).where(JobSignalDO.id == 1).with_for_update())
            if (
                await session.scalar(
                    select(JobRequestDO.id).where(JobRequestDO.request_id == request.request_id)
                )
                is not None
            ):
                return False
            checkpoint = None
            if request.trigger is JobTriggerKind.SCHEDULED:
                checkpoint = (
                    await session.execute(
                        select(JobScheduleDO)
                        .where(JobScheduleDO.job_id == int(request.definition.id))
                        .with_for_update()
                    )
                ).scalar_one_or_none()
                if (
                    checkpoint is not None
                    and self.utc(request.scheduled_at) <= checkpoint.checkpoint
                ):
                    return False
            pending = await session.scalar(
                select(func.count())
                .select_from(JobRequestDO)
                .where(JobRequestDO.state.in_(("pending", "claimed")))
            )
            if pending >= pending_limit:
                raise JobException(JobErrorCodes.CAPACITY)
            session.add(
                JobRequestDO(
                    request_id=request.request_id,
                    job_id=int(request.definition.id),
                    request=request.model_dump(mode="json", by_alias=False),
                    state="pending",
                    ready_at=self.utc(request.ready_at),
                )
            )
            if request.trigger is JobTriggerKind.SCHEDULED:
                if checkpoint is None:
                    session.add(
                        JobScheduleDO(
                            job_id=int(request.definition.id),
                            checkpoint=self.utc(request.scheduled_at),
                        )
                    )
                else:
                    checkpoint.checkpoint = self.utc(request.scheduled_at)
            await session.flush()
        return True

    @override
    async def checkpoint(self, job_id):
        async with self.database.read_session(force_primary=True) as session:
            value = await session.scalar(
                select(JobScheduleDO.checkpoint).where(JobScheduleDO.job_id == int(job_id))
            )
        return None if value is None else value.replace(tzinfo=timezone.utc)

    @override
    async def claim(self, owner, *, exclude_jobs, now):
        async with self.database.transaction() as session:
            # 空轮询不对当前 owner 正在结算的记录加状态索引锁。接管时仍在写入处复核。
            retired = (JobRequestDO.state == "claimed", JobRequestDO.owner != owner)
            if await session.scalar(select(JobRequestDO.id).where(*retired).limit(1)) is not None:
                await session.execute(update(JobRequestDO).where(*retired).values(state="unknown"))
            query = select(JobRequestDO).where(
                JobRequestDO.state == "pending", JobRequestDO.ready_at <= self.utc(now)
            )
            if exclude_jobs:
                query = query.where(
                    JobRequestDO.job_id.not_in([int(value) for value in exclude_jobs])
                )
            row = (
                await session.execute(
                    query.order_by(JobRequestDO.ready_at, JobRequestDO.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
            ).scalar_one_or_none()
            if row is None:
                return None
            row.state, row.owner = ("claimed", owner)
            await session.flush()
            return JobRequest.model_validate_json(json.dumps(row.request))

    @override
    async def finish(self, request_id, owner, state):
        # 接管只将旧请求标为 unknown，不重放；原 owner 返回后仍可提交确定的终态。
        async with self.database.transaction() as session:
            result = await session.execute(
                update(JobRequestDO)
                .where(
                    JobRequestDO.request_id == request_id,
                    JobRequestDO.owner == owner,
                    JobRequestDO.state.in_(("claimed", "unknown")),
                )
                .values(state=state.code)
            )
            if result.rowcount != 1:
                raise JobException(JobErrorCodes.OWNER)

    @override
    async def retry(self, request, owner):
        async with self.database.transaction() as session:
            result = await session.execute(
                update(JobRequestDO)
                .where(
                    JobRequestDO.request_id == request.request_id,
                    JobRequestDO.owner == owner,
                    JobRequestDO.state == "claimed",
                )
                .values(
                    state="pending",
                    owner=None,
                    request=request.model_dump(mode="json", by_alias=False),
                    ready_at=self.utc(request.ready_at),
                )
            )
            if result.rowcount != 1:
                raise JobException(JobErrorCodes.OWNER)

    @override
    async def notify_changed(self):
        async with self.database.transaction() as session:
            result = await session.execute(
                update(JobSignalDO)
                .where(JobSignalDO.id == 1)
                .values(revision=JobSignalDO.revision + 1)
            )
            if result.rowcount != 1:
                raise JobException(JobErrorCodes.CONFIGURATION)

    @override
    async def consume_changes(self):
        async with self.database.read_session(force_primary=True) as session:
            revision = (
                await session.execute(select(JobSignalDO.revision).where(JobSignalDO.id == 1))
            ).scalar_one()
        changed = revision != self.seen_revision
        self.seen_revision = revision
        return changed

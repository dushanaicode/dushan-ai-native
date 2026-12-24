import json
from datetime import datetime, timezone
from uuid import uuid4

from framework.common.exception import ServiceException
from framework.starter_database.public import (
    SessionProvider,
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_job.public import (
    JobService as NativeJobService,
)
from module_infra.convert.job.job_convert import JobConvert
from module_infra.dal.dataobject.job.job_do import JobDO
from module_infra.dal.mapper.job.job_mapper import JobMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.service.job.job_service import JobService


@service(interface=JobService)
class JobServiceImpl(JobService):
    mapper: JobMapper = Inject()
    database: SessionProvider = Inject()
    native: NativeJobService = Inject()

    _DEFAULT_TIMEOUT_SECONDS = 300.0
    _EDITABLE_FIELDS = frozenset(
        {
            "name",
            "handler_name",
            "handler_param",
            "cron_expression",
            "retry_count",
            "retry_interval",
            "monitor_timeout",
        }
    )

    @staticmethod
    def _parse_parameters(parameter: str | None) -> dict:
        parsed = {} if parameter is None or parameter == "" else json.loads(parameter)
        if not isinstance(parsed, dict):
            raise ValueError("任务参数必须是 JSON 对象")
        return parsed

    def _row(self, request, identifier, status):
        values = request.to_write_dict(fields=self._EDITABLE_FIELDS, exclude_unset=False)
        return JobDO(
            id=identifier,
            **values,
            status=status,
            parameters=self._parse_parameters(values["handler_param"]),
            revision=uuid4().hex,
            effective_at=datetime.now(timezone.utc).replace(tzinfo=None),
            max_instances=1,
            timeout_seconds=self._DEFAULT_TIMEOUT_SECONDS,
            retry_backoff=1.0,
            stop_after_failure=False,
        )

    def _updated_row(self, request, old: JobDO) -> JobDO:
        """从已锁原定义出发，仅覆盖声明可编辑字段，保留执行超时、并发和退避运行参数。"""
        changes = request.to_write_dict(fields=self._EDITABLE_FIELDS)
        values = {field: getattr(old, field) for field in self._EDITABLE_FIELDS}
        values.update(changes)
        parsed = (
            self._parse_parameters(changes["handler_param"])
            if "handler_param" in changes
            else old.parameters
        )
        return JobDO(
            id=old.id,
            **values,
            status=old.status,
            parameters=parsed,
            revision=uuid4().hex,
            effective_at=datetime.now(timezone.utc).replace(tzinfo=None),
            max_instances=old.max_instances,
            timeout_seconds=old.timeout_seconds,
            retry_backoff=old.retry_backoff,
            stop_after_failure=old.stop_after_failure,
        )

    @transactional
    async def create_job(self, create_req_vo):
        row = self._row(create_req_vo, self.database.next_id(), 1)
        if await self.mapper.select_by_handler_name(create_req_vo.handler_name) is not None:
            raise ServiceException(ErrorCodeConstants.JOB_HANDLER_EXISTS)
        definition = JobConvert.to_job_definition(row)
        await self.mapper.insert(row)
        await self.native.save(definition)
        return row.id

    @transactional
    async def update_job(self, update_req_vo):
        old = await self._require(update_req_vo.id)
        if old.status != 1:
            raise ServiceException(ErrorCodeConstants.JOB_UPDATE_ONLY_NORMAL_STATUS)
        row = self._updated_row(update_req_vo, old)
        existing = await self.mapper.select_by_handler_name(row.handler_name)
        if existing is not None and existing.id != old.id:
            raise ServiceException(ErrorCodeConstants.JOB_HANDLER_EXISTS)
        await self.native.save(JobConvert.to_job_definition(row))
        await self.mapper.update_by_id(
            JobDO(
                id=row.id,
                name=row.name,
                handler_param=row.handler_param,
                monitor_timeout=row.monitor_timeout,
            )
        )

    @transactional
    async def update_job_status(self, job_id, status):
        row = await self._require(job_id)
        if status not in {1, 2}:
            raise ServiceException(ErrorCodeConstants.JOB_CHANGE_STATUS_INVALID)
        if row.status == status:
            raise ServiceException(ErrorCodeConstants.JOB_CHANGE_STATUS_EQUALS)
        definition = JobConvert.to_job_definition(row).model_copy(
            update={
                "enabled": status == 1,
                "revision": uuid4().hex,
                "effective_at": datetime.now(timezone.utc),
            }
        )
        await self.native.save(definition)

    @transactional
    async def trigger_job(self, job_id):
        await self._require(job_id)
        return await self.native.trigger(str(job_id))

    @transactional
    async def trigger_job_by_handler(self, handler_name, handler_param):
        row = await self.mapper.select_by_handler_name(handler_name)
        if row is None:
            raise ServiceException(ErrorCodeConstants.JOB_NOT_EXISTS)
        row = await self._require(row.id)
        if handler_param != row.handler_param:
            raise ServiceException(ErrorCodeConstants.JOB_PARAMETERS_MISMATCH)
        return await self.native.trigger(str(row.id))

    @transactional
    async def delete_job(self, id):
        await self._require(id)
        await self.native.delete(str(id))

    @transactional
    async def delete_job_batch(self, ids):
        for identifier in ids:
            await self._require(identifier)
        for identifier in ids:
            await self.native.delete(str(identifier))
        return len(ids)

    async def sync_job(self):
        await self.native.synchronize()

    async def get_job(self, job_id):
        return await self.mapper.select_by_id(job_id)

    async def get_job_page(self, page_req_vo):
        return await self.mapper.select_page(page_req_vo)

    async def _require(self, identifier: int) -> JobDO:
        row = await self.mapper.select_for_update(identifier)
        if row is None:
            raise ServiceException(ErrorCodeConstants.JOB_NOT_EXISTS)
        return row

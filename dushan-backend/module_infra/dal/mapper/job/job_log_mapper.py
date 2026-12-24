from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from framework.common.page import PageResult
from framework.common.utils import StrUtils
from framework.starter_database.public import (
    BaseMapper,
)
from framework.starter_di.public import (
    mapper,
)
from module_infra.controller.admin.job.vo.log.job_log_page_req_vo import JobLogPageReqVO
from module_infra.dal.dataobject.job.job_log_do import JobLogDO


@mapper()
class JobLogMapper(BaseMapper[JobLogDO]):
    def __init__(self):
        super().__init__(JobLogDO)

    async def select_active_by_id(self, log_id: int) -> JobLogDO | None:
        """按日志自身读取未删除的历史日志，不依赖父任务是否存在。"""
        stmt = select(JobLogDO).where(JobLogDO.id == log_id, JobLogDO.deleted.is_(False))
        return (await self.read(stmt)).scalar_one_or_none()

    async def select_page(self, req_vo: JobLogPageReqVO) -> PageResult[JobLogDO]:
        """分页查询未删除的任务日志"""
        stmt = select(JobLogDO).where(JobLogDO.deleted.is_(False))
        if req_vo.job_id is not None:
            stmt = stmt.where(JobLogDO.job_id == req_vo.job_id)
        if req_vo.handler_name:
            escaped = StrUtils.escape_like(req_vo.handler_name)
            stmt = stmt.where(JobLogDO.handler_name.ilike(f"%{escaped}%", escape="\\"))
        if req_vo.begin_time:
            stmt = stmt.where(JobLogDO.begin_time >= req_vo.begin_time)
        if req_vo.end_time:
            stmt = stmt.where(JobLogDO.end_time <= req_vo.end_time)
        if req_vo.status is not None:
            stmt = stmt.where(JobLogDO.status == req_vo.status)
        stmt = stmt.order_by(JobLogDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    async def delete_by_create_time_lt(self, create_time: datetime, limit: int) -> int:
        """按每批上限清理到期任务日志，返回累计条数。"""
        return await self.purge_in_batches_by_condition(
            JobLogDO.create_time < create_time, limit=limit
        )

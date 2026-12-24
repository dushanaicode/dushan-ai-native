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
from module_infra.controller.admin.logger.vo.api_error_log.api_error_log_page_req_vo import (
    ApiErrorLogPageReqVO,
)
from module_infra.dal.dataobject.logger.api_error_log_do import ApiErrorLogDO
from module_infra.definitions.enums.logger.api_error_log_process_status_enum import (
    ApiErrorLogProcessStatusEnum,
)


@mapper()
class ApiErrorLogMapper(BaseMapper[ApiErrorLogDO]):
    def __init__(self):
        super().__init__(ApiErrorLogDO)

    async def select_page(self, req_vo: ApiErrorLogPageReqVO) -> PageResult[ApiErrorLogDO]:
        """分页查询 API 错误日志"""
        stmt = select(ApiErrorLogDO)
        if req_vo.user_id is not None:
            stmt = stmt.where(ApiErrorLogDO.user_id == req_vo.user_id)
        if req_vo.user_type is not None:
            stmt = stmt.where(ApiErrorLogDO.user_type == req_vo.user_type)
        if req_vo.application_name:
            stmt = stmt.where(ApiErrorLogDO.application_name == req_vo.application_name)
        if req_vo.request_url:
            escaped = StrUtils.escape_like(req_vo.request_url)
            stmt = stmt.where(ApiErrorLogDO.request_url.ilike(f"%{escaped}%", escape="\\"))
        if req_vo.exception_time is not None:
            start_time, end_time = req_vo.exception_time
            stmt = stmt.where(ApiErrorLogDO.exception_time.between(start_time, end_time))
        if req_vo.process_status is not None:
            stmt = stmt.where(ApiErrorLogDO.process_status == req_vo.process_status)
        stmt = stmt.order_by(ApiErrorLogDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    async def update_process_status_if_init(
        self,
        log_id: int,
        process_status: int,
        process_user_id: int | None,
        process_time: datetime,
    ) -> int:
        """仅当错误日志处于未处理状态时原子更新为终态，返回受影响行数。"""
        return await self.update_by_condition(
            {
                "process_status": process_status,
                "process_user_id": process_user_id,
                "process_time": process_time,
            },
            ApiErrorLogDO.id == log_id,
            ApiErrorLogDO.process_status == ApiErrorLogProcessStatusEnum.INIT.code,
        )

    async def delete_by_create_time_lt(self, create_time: datetime, limit: int) -> int:
        """按每批上限清理到期错误日志，返回累计条数。"""
        return await self.purge_in_batches_by_condition(
            ApiErrorLogDO.create_time < create_time, limit=limit
        )

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import override

from framework.common.dates import DateUtils
from framework.common.page import PageResult
from framework.starter_database.public import (
    SessionProvider,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from module_infra.controller.admin.logger.vo.api_access_log.api_access_log_page_req_vo import (
    ApiAccessLogPageReqVO,
)
from module_infra.dal.dataobject.logger.api_access_log_do import ApiAccessLogDO
from module_infra.dal.mapper.logger.api_access_log_mapper import ApiAccessLogMapper
from module_infra.service.logger.api_access_log_service import ApiAccessLogService
from module_infra.spi.logger.dto.api_access_log_create_req_dto import ApiAccessLogCreateReqDTO
from module_infra.spi.logger.log_subject_resolver import normalize_audit_subject
from module_system.api.auth.workload_api import WorkloadApi


@service(interface=ApiAccessLogService)
class ApiAccessLogServiceImpl(ApiAccessLogService):
    api_access_log_mapper: ApiAccessLogMapper = Inject()
    date_utils: DateUtils = Inject()

    @override
    async def create_api_access_log(self, create_req_dto: ApiAccessLogCreateReqDTO) -> None:
        user_id, user_type = normalize_audit_subject(
            create_req_dto.user_id, create_req_dto.user_type
        )
        values = create_req_dto.model_dump(by_alias=False)
        values["user_id"] = user_id
        values["user_type"] = user_type
        async with self.workloads.scope("infra.log.write"):
            with self.database.scope():
                await self.api_access_log_mapper.insert(ApiAccessLogDO(**values))

    @override
    async def get_api_access_log_page(
        self, page_req_vo: ApiAccessLogPageReqVO
    ) -> PageResult[ApiAccessLogDO]:
        return await self.api_access_log_mapper.select_page(page_req_vo)

    @override
    async def clean_access_log(self, exceed_day: int, delete_limit: int) -> int:
        """清理超过保留天数的访问日志。"""
        expire_date = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=exceed_day)
        return await self.api_access_log_mapper.delete_by_create_time_lt(expire_date, delete_limit)

    workloads: WorkloadApi = Inject()
    database: SessionProvider = Inject()

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import override

from framework.common.dates import DateUtils
from framework.common.exception import IllegalArgumentException, ServiceException
from framework.common.page import PageResult
from framework.starter_database.public import (
    SessionProvider,
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from module_infra.controller.admin.logger.vo.api_error_log.api_error_log_page_req_vo import (
    ApiErrorLogPageReqVO,
)
from module_infra.dal.dataobject.logger.api_error_log_do import ApiErrorLogDO
from module_infra.dal.mapper.logger.api_error_log_mapper import ApiErrorLogMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.definitions.enums.logger.api_error_log_process_status_enum import (
    ApiErrorLogProcessStatusEnum,
)
from module_infra.service.logger.api_error_log_service import ApiErrorLogService
from module_infra.spi.logger.dto.api_error_log_create_req_dto import ApiErrorLogCreateReqDTO
from module_infra.spi.logger.log_subject_resolver import normalize_audit_subject
from module_system.api.auth.workload_api import WorkloadApi


@service(interface=ApiErrorLogService)
class ApiErrorLogServiceImpl(ApiErrorLogService):
    api_error_log_mapper: ApiErrorLogMapper = Inject()
    date_utils: DateUtils = Inject()

    @override
    async def create_api_error_log(self, create_req_dto: ApiErrorLogCreateReqDTO) -> None:
        user_id, user_type = normalize_audit_subject(
            create_req_dto.user_id, create_req_dto.user_type
        )
        values = create_req_dto.model_dump(by_alias=False)
        values["user_id"] = user_id
        values["user_type"] = user_type
        async with self.workloads.scope("infra.log.write"):
            with self.database.scope():
                await self.api_error_log_mapper.insert(ApiErrorLogDO(**values))

    @override
    async def get_api_error_log_page(
        self, page_req_vo: ApiErrorLogPageReqVO
    ) -> PageResult[ApiErrorLogDO]:
        return await self.api_error_log_mapper.select_page(page_req_vo)

    _TERMINAL_PROCESS_STATUSES = frozenset(
        {
            ApiErrorLogProcessStatusEnum.DONE.code,
            ApiErrorLogProcessStatusEnum.IGNORE.code,
        }
    )

    @override
    @transactional
    async def update_api_error_log_process(
        self, log_id: int, process_status: int, process_user_id: int | None
    ) -> None:
        """仅允许从初始态条件更新 API 错误日志为已处理或已忽略，防止并发覆盖。"""
        if (
            isinstance(process_status, bool)
            or process_status not in self._TERMINAL_PROCESS_STATUSES
        ):
            raise IllegalArgumentException(
                msg="处理状态只能是已处理(1)或已忽略(2)",
                message_key="validation.infra.log.process_status",
            )
        error_log = await self.api_error_log_mapper.select_by_id(log_id)
        if error_log is None:
            raise ServiceException(ErrorCodeConstants.API_ERROR_LOG_NOT_FOUND)
        if error_log.process_status != ApiErrorLogProcessStatusEnum.INIT.code:
            raise ServiceException(ErrorCodeConstants.API_ERROR_LOG_PROCESSED)
        updated = await self.api_error_log_mapper.update_process_status_if_init(
            log_id=log_id,
            process_status=process_status,
            process_user_id=process_user_id,
            process_time=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        if updated == 0:
            raise ServiceException(ErrorCodeConstants.API_ERROR_LOG_PROCESSED)

    @override
    async def clean_error_log(self, exceed_day: int, delete_limit: int) -> int:
        """清理超过保留天数的错误日志。"""
        expire_date = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=exceed_day)
        return await self.api_error_log_mapper.delete_by_create_time_lt(expire_date, delete_limit)

    workloads: WorkloadApi = Inject()
    database: SessionProvider = Inject()

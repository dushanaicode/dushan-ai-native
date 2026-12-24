from typing import override

from framework.starter_di.public import (
    DiTaskRunner,
    Inject,
    service,
)
from framework.starter_security.public import (
    SecuritySettings,
)
from framework.starter_web.context.error_log_record import ErrorLogRecord
from framework.starter_web.spi.error_log_provider import ErrorLogProvider
from module_infra.service.logger.api_error_log_service import ApiErrorLogService
from module_infra.spi.logger.dto.api_error_log_create_req_dto import ApiErrorLogCreateReqDTO
from module_infra.spi.logger.log_subject_resolver import resolve_record_subject


@service(interface=ErrorLogProvider)
class ApiErrorLogServiceProviderAdapter(ErrorLogProvider):
    service: ApiErrorLogService = Inject()
    settings: SecuritySettings = Inject()
    tasks: DiTaskRunner = Inject()

    @override
    async def write(self, record: ErrorLogRecord) -> None:
        """将框架错误事实映射为业务日志，并在独立执行域内持久化。"""
        user_id, user_type = resolve_record_subject(record.account_id, record.domain, record.realm)
        dto = ApiErrorLogCreateReqDTO(
            user_id=user_id,
            user_type=user_type,
            application_name=self.settings.application_id,
            request_method=record.method,
            request_url=record.route,
            request_params={},
            user_ip=record.client_ip,
            user_agent=record.user_agent,
            exception_time=record.exception_time,
            exception_name=record.exception_name,
            exception_message=record.exception_message,
            exception_root_cause_message="",
            exception_stack_trace=record.exception_stack_trace,
            exception_class_name=record.exception_class_name,
            exception_file_name=record.exception_file_name,
            exception_method_name=record.exception_method_name,
            exception_line_number=record.exception_line_number,
            trace_id=record.trace_id,
        )
        await self.tasks.run_isolated(self.service.create_api_error_log, dto)

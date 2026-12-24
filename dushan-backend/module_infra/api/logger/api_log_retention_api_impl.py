from typing import override

from framework.common.enums import UserTypeEnum
from framework.starter_di.public import Inject, service
from module_infra.api.logger.api_log_retention_api import ApiLogRetentionApi
from module_infra.dal.mapper.logger.api_access_log_mapper import ApiAccessLogMapper
from module_infra.dal.mapper.logger.api_error_log_mapper import ApiErrorLogMapper


@service(interface=ApiLogRetentionApi)
class ApiLogRetentionApiImpl(ApiLogRetentionApi):
    access: ApiAccessLogMapper = Inject()
    errors: ApiErrorLogMapper = Inject()

    @override
    async def purge_member_logs(self, user_ids: list[int], batch_size: int) -> int:
        """按日志主体清理，不匹配 URL、业务编号和请求内容。"""
        count = 0
        for mapper in (self.access, self.errors):
            count += await mapper.purge_in_batches_by_condition(
                mapper.model.user_type == UserTypeEnum.MEMBER.code,
                mapper.model.user_id.in_(user_ids),
                limit=batch_size,
            )
        return count

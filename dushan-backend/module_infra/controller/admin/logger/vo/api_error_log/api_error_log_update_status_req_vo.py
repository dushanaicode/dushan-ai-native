from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import (
    SnowflakeIdInput,
)
from framework.common.schemas import BaseRequestVO
from module_infra.definitions.enums.logger.api_error_log_process_status_enum import (
    ApiErrorLogProcessStatusEnum,
)

_ALLOWED_PROCESS_STATUSES = frozenset(
    {
        ApiErrorLogProcessStatusEnum.DONE.code,
        ApiErrorLogProcessStatusEnum.IGNORE.code,
    }
)


class ApiErrorLogUpdateStatusReqVO(BaseRequestVO):
    """管理后台 - API 错误日志更新处理状态 Request VO"""

    id: Annotated[SnowflakeIdInput, Field(..., description="日志编号")]
    process_status: Annotated[int, Field(..., description="处理状态（1-已处理，2-已忽略）")]
    model_config = {"json_schema_extra": {"examples": [{"id": "1024", "processStatus": 1}]}}

    @field_validator("process_status", mode="before")
    @classmethod
    def _reject_bool_process_status(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise PydanticCustomError(
                "validation.infra.log.process_status", "处理状态只能是已处理(1)或已忽略(2)"
            )
        return value

    @field_validator("process_status")
    @classmethod
    def _validate_process_status(cls, value: int) -> int:
        if value not in _ALLOWED_PROCESS_STATUSES:
            raise PydanticCustomError(
                "validation.infra.log.process_status", "处理状态只能是已处理(1)或已忽略(2)"
            )
        return value

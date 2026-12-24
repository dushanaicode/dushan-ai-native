from typing import Annotated, Any

from pydantic import Field, Json, TypeAdapter, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import (
    SnowflakeIdInput,
)
from framework.common.schemas import BaseRequestVO
from framework.common.validator import NotEmpty, NotNull, Pattern, Size, validate_field
from framework.starter_job.public import CronSchedule, JobException

_PARAMETERS = TypeAdapter(Json[dict[str, Any]])
# 与 framework/starter_job/model/job_definition.py 中 JobDefinition 契约保持一致
_HANDLER_NAME_PATTERN = r"^[a-z][a-z0-9_.:-]{0,127}$"
_HANDLER_NAME_ERROR_MSG = (
    "处理器名称须以小写字母开头，只能包含小写字母、数字和 _ . : -，最长 128 个字符"
)
_MAX_RETRY_COUNT = 100
_MAX_RETRY_INTERVAL_MS = 86_400_000
_MAX_MONITOR_TIMEOUT_MS = 2_147_483_647


class JobSaveReqVO(BaseRequestVO):
    """管理后台 - 定时任务创建/修改 Request VO"""

    id: Annotated[SnowflakeIdInput | None, Field(default=None, description="任务编号")]
    name: Annotated[str, Field(..., description="任务名称")]
    handler_name: Annotated[str, Field(..., description="处理器的名字")]
    handler_param: Annotated[str | None, Field(default=None, description="处理器的参数")]
    cron_expression: Annotated[str, Field(..., description="五段 CRON 表达式（分 时 日 月 周）")]
    retry_count: Annotated[
        int, Field(..., ge=0, le=_MAX_RETRY_COUNT, description="重试次数（0-100）")
    ]
    retry_interval: Annotated[
        int, Field(..., ge=0, le=_MAX_RETRY_INTERVAL_MS, description="重试间隔（毫秒，0-86400000）")
    ]
    monitor_timeout: Annotated[
        int | None,
        Field(
            default=None,
            ge=1,
            le=_MAX_MONITOR_TIMEOUT_MS,
            description="监控超时时间（毫秒，为空表示关闭监控，开启须为正整数）",
        ),
    ]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "id": "1024",
                    "name": "定时清理任务日志",
                    "handlerName": "infra.job.log.clean",
                    "handlerParam": "{}",
                    "cronExpression": "0 2 * * *",
                    "retryCount": 3,
                    "retryInterval": 1000,
                    "monitorTimeout": 60000,
                }
            ]
        }
    }

    @field_validator("handler_param")
    @classmethod
    def _validate_handler_param(cls, value: str | None) -> str | None:
        """校验任务参数为 JSON 对象，保留未填写参数的既有语义和字符串协议。"""
        if value is not None and value != "":
            _PARAMETERS.validate_python(value)
        return value

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.job.name_required",
            NotEmpty.require_not_empty,
            field_name="name",
            value=v,
            error_msg="任务名称不能为空",
        )
        return v

    @field_validator("handler_name", mode="before")
    @classmethod
    def _validate_handler_name(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.job.handler_required",
            NotEmpty.require_not_empty,
            field_name="handler_name",
            value=v,
            error_msg="处理器的名字不能为空",
        )
        validate_field(
            "validation.infra.job.handler_invalid",
            Size.require_size,
            field_name="handler_name",
            value=v,
            min_length=1,
            max_length=128,
            error_msg=_HANDLER_NAME_ERROR_MSG,
        )
        validate_field(
            "validation.infra.job.handler_invalid",
            Pattern.require_pattern,
            field_name="handler_name",
            value=v,
            pattern=_HANDLER_NAME_PATTERN,
            error_msg=_HANDLER_NAME_ERROR_MSG,
        )
        return v

    @field_validator("cron_expression", mode="before")
    @classmethod
    def _validate_cron_expression(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.job.cron_required",
            NotEmpty.require_not_empty,
            field_name="cron_expression",
            value=v,
            error_msg="CRON 表达式不能为空",
        )
        if not isinstance(v, str):
            raise PydanticCustomError("validation.infra.job.cron_string", "CRON 表达式须为字符串")
        try:
            CronSchedule(v, "UTC")
        except JobException as error:
            raise PydanticCustomError(
                "validation.infra.job.cron_format",
                "CRON 表达式须为合法的五段格式（分 时 日 月 周）",
            ) from error
        return v

    @field_validator("retry_count", mode="before")
    @classmethod
    def _validate_retry_count(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.job.retry_count_required",
            NotNull.require_not_null,
            field_name="retry_count",
            value=v,
            error_msg="重试次数不能为空",
        )
        if isinstance(v, bool) or not isinstance(v, int):
            raise PydanticCustomError(
                "validation.infra.job.retry_count", "重试次数须为 0 到 100 的整数"
            )
        return v

    @field_validator("retry_interval", mode="before")
    @classmethod
    def _validate_retry_interval(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.job.interval_required",
            NotNull.require_not_null,
            field_name="retry_interval",
            value=v,
            error_msg="重试间隔不能为空",
        )
        if isinstance(v, bool) or not isinstance(v, int):
            raise PydanticCustomError(
                "validation.infra.job.interval", "重试间隔须为 0 到 86400000 毫秒的整数"
            )
        return v

    @field_validator("monitor_timeout", mode="before")
    @classmethod
    def _validate_monitor_timeout(cls, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, int):
            raise PydanticCustomError(
                "validation.infra.job.timeout", "监控超时时间须为空或正整数毫秒值"
            )
        return v

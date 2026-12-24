from contextlib import asynccontextmanager, nullcontext
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from framework.common.enums import UserTypeEnum
from framework.common.exception import IllegalArgumentException
from module_infra.service.logger.api_access_log_service_impl import ApiAccessLogServiceImpl
from module_infra.service.logger.api_error_log_service_impl import ApiErrorLogServiceImpl
from module_infra.spi.logger.dto.api_access_log_create_req_dto import ApiAccessLogCreateReqDTO
from module_infra.spi.logger.dto.api_error_log_create_req_dto import ApiErrorLogCreateReqDTO

ACCESS_VALUES = {
    "application_name": "test-app",
    "request_method": "GET",
    "request_url": "/items",
    "user_ip": "",
    "user_agent": "",
    "begin_time": datetime(2026, 10, 6),
    "end_time": datetime(2026, 10, 6),
    "duration": 0,
    "result_code": 0,
}
ERROR_VALUES = {
    "application_name": "test-app",
    "request_method": "GET",
    "request_url": "/items",
    "request_params": {},
    "user_ip": "",
    "user_agent": "",
    "exception_time": datetime(2026, 10, 6),
    "exception_name": "RuntimeError",
    "exception_message": "",
    "exception_root_cause_message": "",
    "exception_stack_trace": "",
    "exception_class_name": "builtins",
    "exception_file_name": "",
    "exception_method_name": "",
    "exception_line_number": 0,
    "trace_id": "",
}


@pytest.mark.parametrize(
    ("dto_type", "values"),
    [(ApiAccessLogCreateReqDTO, ACCESS_VALUES), (ApiErrorLogCreateReqDTO, ERROR_VALUES)],
)
def test_logger_dtos_preserve_valid_empty_and_zero_values(dto_type, values):
    """空串、空字典和零值继续表达匿名请求及无异常栈信息。"""
    dto = dto_type(**values)
    assert dto.model_dump(include=set(values)) == values
    assert dto.user_id is None


@pytest.mark.parametrize(
    ("dto_type", "values", "field"),
    [
        (dto_type, values, field)
        for dto_type, values in (
            (ApiAccessLogCreateReqDTO, ACCESS_VALUES),
            (ApiErrorLogCreateReqDTO, ERROR_VALUES),
        )
        for field in values
    ],
)
def test_logger_required_fields_reject_none_with_native_type_error(dto_type, values, field):
    """必填字段由声明类型拒绝 None，并定位到原字段。"""
    with pytest.raises(ValidationError) as error:
        dto_type(**(values | {field: None}))
    details = error.value.errors(include_url=False)
    assert len(details) == 1
    assert details[0]["loc"] == (field,)
    assert details[0]["type"].endswith("_type")


def test_error_request_params_are_required_and_reject_none_assignment():
    """请求参数必须显式传字典，构造与赋值使用同一契约。"""
    values = {key: value for key, value in ERROR_VALUES.items() if key != "request_params"}
    with pytest.raises(ValidationError) as missing:
        ApiErrorLogCreateReqDTO(**values)
    assert missing.value.errors()[0]["type"] == "missing"
    assert missing.value.errors()[0]["loc"] == ("request_params",)

    dto = ApiErrorLogCreateReqDTO(**ERROR_VALUES)
    with pytest.raises(ValidationError) as invalid:
        dto.request_params = None
    assert invalid.value.errors()[0]["type"] == "dict_type"


@pytest.mark.parametrize(
    ("dto_type", "values", "field", "limit"),
    [
        (ApiAccessLogCreateReqDTO, ACCESS_VALUES, "result_msg", 512),
        (ApiErrorLogCreateReqDTO, ERROR_VALUES, "exception_message", 512),
        (ApiErrorLogCreateReqDTO, ERROR_VALUES, "exception_root_cause_message", 512),
        (ApiErrorLogCreateReqDTO, ERROR_VALUES, "exception_stack_trace", 2048),
    ],
)
@pytest.mark.parametrize("as_bytes", [False, True])
def test_logger_messages_truncate_after_text_validation(dto_type, values, field, limit, as_bytes):
    """字符串及合法 UTF-8 字节解码后都按字符截断，赋值时同样生效。"""
    message = "异常" * (limit + 1)
    value = message.encode() if as_bytes else message
    dto = dto_type(**(values | {field: value}))
    assert getattr(dto, field) == message[:limit]
    setattr(dto, field, value)
    assert getattr(dto, field) == message[:limit]


@pytest.mark.parametrize("message", [None, "", "正常提示"])
def test_access_log_keeps_optional_result_message(message):
    """访问日志允许省略结果提示，并保留已提供的短文本。"""
    assert ApiAccessLogCreateReqDTO(**ACCESS_VALUES).result_msg is None
    assert ApiAccessLogCreateReqDTO(**ACCESS_VALUES, result_msg=message).result_msg == message


@pytest.mark.parametrize(
    ("dto_type", "values"),
    [(ApiAccessLogCreateReqDTO, ACCESS_VALUES), (ApiErrorLogCreateReqDTO, ERROR_VALUES)],
)
@pytest.mark.parametrize(
    ("user_id", "user_type"),
    [
        (None, None),
        (None, 0),
        (0, UserTypeEnum.ADMIN.code),
        (42, UserTypeEnum.MEMBER.code),
        (42, UserTypeEnum.ADMIN.code),
        (42, UserTypeEnum.CLIENT.code),
    ],
)
def test_logger_dtos_accept_complete_subject_identities_and_anonymous(
    dto_type, values, user_id, user_type
):
    """匿名、显式零值以及三类完整主体均可通过 DTO 校验。"""
    dto = dto_type(**(values | {"user_id": user_id, "user_type": user_type}))
    assert (dto.user_id, dto.user_type) == (user_id, user_type)


@pytest.mark.parametrize(
    ("dto_type", "values"),
    [(ApiAccessLogCreateReqDTO, ACCESS_VALUES), (ApiErrorLogCreateReqDTO, ERROR_VALUES)],
)
@pytest.mark.parametrize(
    ("user_id", "user_type"),
    [
        (42, None),
        (0, None),
        (42, 0),
        (42, 99),
        (None, UserTypeEnum.ADMIN.code),
        (None, UserTypeEnum.MEMBER.code),
        (None, UserTypeEnum.CLIENT.code),
        (None, 99),
        (-1, UserTypeEnum.ADMIN.code),
        (True, UserTypeEnum.ADMIN.code),
        (42, True),
    ],
)
def test_logger_dtos_reject_incomplete_or_contradictory_subject_identities(
    dto_type, values, user_id, user_type
):
    """有用户编号却缺主体类型、匿名带非零类型、未知类型与布尔主体在 DTO 边界直接拒绝。"""
    with pytest.raises(ValidationError):
        dto_type(**(values | {"user_id": user_id, "user_type": user_type}))


@pytest.mark.parametrize(
    ("service_type", "mapper_attr", "method_name", "base_values"),
    [
        (ApiAccessLogServiceImpl, "api_access_log_mapper", "create_api_access_log", ACCESS_VALUES),
        (ApiErrorLogServiceImpl, "api_error_log_mapper", "create_api_error_log", ERROR_VALUES),
    ],
)
async def test_logger_services_reject_missing_user_type_before_opening_workload_or_database(
    service_type, mapper_attr, method_name, base_values
):
    """即使绕过 DTO 校验，服务层也拒绝有用户编号却缺少用户类型，且仅匿名映射为 0。"""
    entered_workload = []
    inserted = []

    @asynccontextmanager
    async def workload_scope(capability):
        entered_workload.append(capability)
        yield

    service = service_type()
    setattr(service, mapper_attr, SimpleNamespace(insert=AsyncMock(side_effect=inserted.append)))
    service.workloads = SimpleNamespace(scope=workload_scope)
    service.database = SimpleNamespace(scope=nullcontext)

    bad_payload = SimpleNamespace(
        user_id=42,
        user_type=None,
        model_dump=lambda by_alias=False: {**base_values, "user_id": 42, "user_type": None},
    )
    with pytest.raises(IllegalArgumentException, match="缺少用户类型"):
        await getattr(service, method_name)(bad_payload)
    assert entered_workload == []
    assert inserted == []

    anon_payload = SimpleNamespace(
        user_id=None,
        user_type=None,
        model_dump=lambda by_alias=False: {**base_values, "user_id": None, "user_type": None},
    )
    await getattr(service, method_name)(anon_payload)
    assert entered_workload == ["infra.log.write"]
    assert len(inserted) == 1
    assert (inserted[0].user_id, inserted[0].user_type) == (None, 0)

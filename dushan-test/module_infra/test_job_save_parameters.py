from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from framework.common.exception import ServiceException
from framework.common.exception.constants.global_error_code_constants import (
    GlobalErrorCodeConstants,
)
from framework.starter_di.public import ApplicationContext
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from module_infra.controller.admin.job.vo.job.job_save_req_vo import JobSaveReqVO
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.service.job.job_service_impl import JobServiceImpl

pytestmark = pytest.mark.unit


@pytest.fixture
def payload():
    """构造真实保存 VO 的最小请求。"""
    return {
        "name": "测试任务",
        "handlerName": "test.job",
        "cronExpression": "0 0 * * *",
        "retryCount": 0,
        "retryInterval": 0,
    }


@pytest.mark.parametrize("parameter", [None, "", "{}", '{"count":2,"nested":{"enabled":true}}'])
def test_json_object_keeps_string_contract_and_empty_semantics(payload, parameter):
    """合法输入保持字符串协议及空参数语义，既有 Service 得到确定字典。"""
    request = JobSaveReqVO(**payload, handlerParam=parameter)
    assert request.handler_param == parameter
    service = JobServiceImpl()
    row = service._row(request, 1, 1)
    assert row.handler_param == parameter
    assert row.parameters == (
        {"count": 2, "nested": {"enabled": True}} if parameter and "count" in parameter else {}
    )


@pytest.mark.parametrize(
    "parameter", ["[]", "null", "42", "true", '"text"', "{", "dushan_job", " ", {"count": 2}]
)
async def test_invalid_parameters_are_field_errors_before_service(payload, parameter):
    """非法 JSON 和非对象通过统一字段错误返回，业务保存不会运行。"""
    app = FastAPI()
    GlobalExceptionHandler().register(app)
    save = Mock()

    @app.post("/job")
    async def create(request: JobSaveReqVO):
        """使用实际请求模型验证字段边界。"""
        save(request)
        return {"code": 0}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/job", json={**payload, "handlerParam": parameter})
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code
    assert body["error"]["fields"][0]["field"] == "handlerParam"
    save.assert_not_called()


@pytest.fixture
def job_service(monkeypatch):
    @asynccontextmanager
    async def transaction(**kwargs):
        yield

    service = JobServiceImpl()
    service.database = SimpleNamespace(next_id=Mock(return_value=3), transaction=transaction)
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _: service.database)
    service.mapper = SimpleNamespace(
        select_for_update=AsyncMock(),
        select_by_handler_name=AsyncMock(),
        insert=AsyncMock(),
        update_by_id=AsyncMock(),
    )
    service.native = SimpleNamespace(save=AsyncMock(), trigger=AsyncMock(), delete=AsyncMock())
    return service


@pytest.mark.parametrize("operation", ["create", "update"])
async def test_duplicate_handler_rejected_without_disclosing_job_name(
    job_service, payload, operation
):
    request = JobSaveReqVO(**payload)
    other = job_service._row(request, 2, 1)
    other.name = "private job name"
    job_service.mapper.select_by_handler_name.return_value = other
    job_service.mapper.select_for_update.return_value = job_service._row(request, 1, 1)
    with pytest.raises(ServiceException) as error:
        if operation == "create":
            await job_service.create_job(request)
        else:
            await job_service.update_job(JobSaveReqVO(**payload, id="1"))
    assert error.value.error_code == ErrorCodeConstants.JOB_HANDLER_EXISTS
    assert other.name not in str(error.value)
    job_service.mapper.insert.assert_not_awaited()
    job_service.mapper.update_by_id.assert_not_awaited()
    job_service.native.save.assert_not_awaited()


async def test_trigger_rechecks_deleted_job_after_handler_lookup(job_service, payload):
    stale = job_service._row(JobSaveReqVO(**payload), 1, 1)
    job_service.mapper.select_by_handler_name.return_value = stale
    job_service.mapper.select_for_update.return_value = None
    with pytest.raises(ServiceException) as error:
        await job_service.trigger_job_by_handler(stale.handler_name, stale.handler_param)
    assert error.value.error_code == ErrorCodeConstants.JOB_NOT_EXISTS
    job_service.mapper.select_for_update.assert_awaited_once_with(stale.id)
    job_service.native.trigger.assert_not_awaited()


async def test_batch_delete_checks_every_job_before_writing(job_service, payload):
    job_service.mapper.select_for_update.side_effect = [
        job_service._row(JobSaveReqVO(**payload), 1, 1),
        None,
    ]
    with pytest.raises(ServiceException) as error:
        await job_service.delete_job_batch([1, 2])
    assert error.value.error_code == ErrorCodeConstants.JOB_NOT_EXISTS
    job_service.native.delete.assert_not_awaited()


@pytest.mark.parametrize(
    "operation,save,trigger,delete",
    [
        ("create", 1, 0, 0),
        ("update", 1, 0, 0),
        ("enable", 1, 0, 0),
        ("disable", 1, 0, 0),
        ("trigger", 0, 1, 0),
        ("delete", 0, 0, 1),
        ("delete_batch", 0, 0, 1),
    ],
)
async def test_job_operation_calls_scheduler_once(
    job_service, payload, operation, save, trigger, delete
):
    """单个任务操作成功时只调用一次对应的调度方法。"""
    request = JobSaveReqVO(**payload)
    row = job_service._row(request, 1, 2 if operation == "enable" else 1)
    job_service.mapper.select_for_update.return_value = row

    match operation:
        case "create":
            job_service.mapper.select_by_handler_name.return_value = None
            assert await job_service.create_job(request) == 3
        case "update":
            job_service.mapper.select_by_handler_name.return_value = row
            await job_service.update_job(JobSaveReqVO(**payload, id="1"))
        case "enable":
            await job_service.update_job_status(1, 1)
        case "disable":
            await job_service.update_job_status(1, 2)
        case "trigger":
            await job_service.trigger_job(1)
        case "delete":
            await job_service.delete_job(1)
        case "delete_batch":
            assert await job_service.delete_job_batch([1]) == 1

    assert job_service.native.save.await_count == save
    assert job_service.native.trigger.await_count == trigger
    assert job_service.native.delete.await_count == delete


@pytest.mark.parametrize("clear", [False, True])
async def test_update_retry_preserves_job_and_scheduler_parameters(job_service, payload, clear):
    old = job_service._row(
        JobSaveReqVO(**payload, handlerParam='{"count":2}', monitorTimeout=1234), 1, 1
    )
    job_service.mapper.select_for_update.return_value = old
    job_service.mapper.select_by_handler_name.return_value = old
    payload["retryCount"] = 3
    if clear:
        payload.update(handlerParam=None, monitorTimeout=None)

    await job_service.update_job(JobSaveReqVO(**payload, id="1"))

    written = job_service.mapper.update_by_id.await_args.args[0]
    assert written.handler_param == (None if clear else '{"count":2}')
    assert written.monitor_timeout == (None if clear else 1234)
    definition = job_service.native.save.await_args.args[0]
    assert definition.max_retries == 3
    assert definition.parameters == ({} if clear else {"count": 2})

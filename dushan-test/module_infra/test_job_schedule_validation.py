from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from framework.common.exception.constants.global_error_code_constants import (
    GlobalErrorCodeConstants,
)
from framework.starter_di.public import ApplicationContext
from framework.starter_job.public import CronSchedule
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from module_infra.controller.admin.job.vo.job.job_resp_vo import JobRespVO
from module_infra.controller.admin.job.vo.job.job_save_req_vo import JobSaveReqVO
from module_infra.dal.dataobject.job.job_do import JobDO
from module_infra.service.job.job_service_impl import JobServiceImpl

pytestmark = pytest.mark.unit


def _base_payload() -> dict:
    return {
        "name": "定时清理任务日志",
        "handlerName": "infra.job.log.clean",
        "handlerParam": "{}",
        "cronExpression": "0 2 * * *",
        "retryCount": 0,
        "retryInterval": 0,
        "monitorTimeout": None,
    }


@pytest.mark.parametrize(
    "overrides",
    [
        {"retryCount": 0, "retryInterval": 0, "monitorTimeout": None},
        {"retryCount": 100, "retryInterval": 86_400_000, "monitorTimeout": 1},
        {"retryCount": 3, "retryInterval": 1000, "monitorTimeout": 60_000},
        {"cronExpression": "*/15 * * * *"},
    ],
)
def test_job_save_vo_accepts_contract_boundaries(overrides):
    """解码阶段接受 0/100 重试、0/86400000 间隔、空或正整数监控超时与合法五段 Cron。"""
    vo = JobSaveReqVO.model_validate({**_base_payload(), **overrides})
    assert 0 <= vo.retry_count <= 100
    assert 0 <= vo.retry_interval <= 86_400_000
    assert vo.monitor_timeout is None or vo.monitor_timeout >= 1


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("monitorTimeout", 0),
        ("monitorTimeout", -1),
        ("monitorTimeout", True),
        ("monitorTimeout", 2_147_483_648),
        ("retryCount", -1),
        ("retryCount", 101),
        ("retryCount", True),
        ("retryInterval", -1),
        ("retryInterval", 86_400_001),
        ("retryInterval", False),
        ("cronExpression", "0/10 * * * * *"),
        ("cronExpression", "99 * * * *"),
        ("cronExpression", "not-a-cron"),
    ],
)
async def test_job_save_vo_rejects_out_of_range_and_six_field_cron_at_decode(field, bad_value):
    """越界重试、0 监控超时与六段/非法 Cron 在请求解码阶段即返回 422 字段错误。"""
    with pytest.raises(ValidationError):
        JobSaveReqVO.model_validate({**_base_payload(), field: bad_value})

    app = FastAPI()
    GlobalExceptionHandler().register(app)
    called = Mock()

    @app.post("/job")
    async def create(request: JobSaveReqVO):
        called(request)
        return {"code": 0}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post("/job", json={**_base_payload(), field: bad_value})
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code
    assert body["error"]["fields"][0]["field"] == field
    called.assert_not_called()


def test_job_vo_openapi_examples_conform_to_five_field_scheduler_contract():
    """请求与响应 VO 的 OpenAPI 示例均符合五段 Cron、合法处理器名与 JSON 参数契约。"""
    save_example = JobSaveReqVO.model_config["json_schema_extra"]["examples"][0]
    save_vo = JobSaveReqVO.model_validate(save_example)
    assert save_vo.handler_name == "infra.job.log.clean"
    assert CronSchedule(save_vo.cron_expression, "UTC").expression == save_vo.cron_expression

    resp_example = JobRespVO.model_config["json_schema_extra"]["examples"][0]
    resp_vo = JobRespVO.model_validate(resp_example)
    assert resp_vo.status == 1
    assert resp_vo.handler_name == "infra.job.log.clean"
    assert resp_vo.handler_param == "{}"
    assert CronSchedule(resp_vo.cron_expression, "UTC").expression == resp_vo.cron_expression
    assert "五段" in JobSaveReqVO.model_fields["cron_expression"].description
    assert "五段" in JobRespVO.model_fields["cron_expression"].description


async def test_job_create_and_update_preserve_execution_timeout_and_runtime_options(monkeypatch):
    """新建与更新作业时监控超时不改写执行超时上限，更新从原定义出发保留非可编辑运行参数。"""

    @asynccontextmanager
    async def transaction(**kwargs):
        yield

    service = JobServiceImpl()
    service.database = SimpleNamespace(next_id=Mock(return_value=101), transaction=transaction)
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _: service.database)
    service.mapper = SimpleNamespace(
        select_for_update=AsyncMock(),
        select_by_handler_name=AsyncMock(return_value=None),
        insert=AsyncMock(),
        update_by_id=AsyncMock(),
    )
    service.native = SimpleNamespace(save=AsyncMock(), trigger=AsyncMock(), delete=AsyncMock())

    # 1. 新建带 60000ms 监控超时的任务：执行超时仍为默认 300.0s，不被压缩为 60.0s。
    create_req = JobSaveReqVO.model_validate({**_base_payload(), "monitorTimeout": 60_000})
    await service.create_job(create_req)
    created_def = service.native.save.await_args.args[0]
    assert created_def.timeout_seconds == 300.0
    assert service.mapper.insert.await_args.args[0].monitor_timeout == 60_000

    # 2. 更新已有任务（带自定义执行超时、并发上限、退避系数和失败即停）：仅改名称与监控超时，运行参数逐项不变。
    existing = JobDO(
        id=101,
        name="旧任务名",
        status=1,
        handler_name="infra.job.log.clean",
        handler_param="{}",
        parameters={},
        cron_expression="0 2 * * *",
        retry_count=2,
        retry_interval=5000,
        monitor_timeout=60_000,
        revision="rev-1",
        effective_at=datetime.now(UTC).replace(tzinfo=None),
        max_instances=4,
        timeout_seconds=900.0,
        retry_backoff=2.5,
        stop_after_failure=True,
    )
    service.mapper.select_for_update.return_value = existing
    service.mapper.select_by_handler_name.return_value = existing
    service.native.save.reset_mock()

    update_req = JobSaveReqVO.model_validate(
        {
            **_base_payload(),
            "id": "101",
            "name": "改名后的任务",
            "retryCount": 5,
            "retryInterval": 2000,
            "monitorTimeout": 60_000,
        }
    )
    await service.update_job(update_req)
    saved_def = service.native.save.await_args.args[0]
    assert saved_def.timeout_seconds == 900.0
    assert saved_def.max_instances == 4
    assert saved_def.retry_backoff == 2.5
    assert saved_def.stop_after_failure is True
    assert saved_def.max_retries == 5
    assert saved_def.retry_seconds == 2.0

    # 关闭监控（monitorTimeout=None）同样保留原执行超时 900.0s。
    service.native.save.reset_mock()
    update_no_monitor = JobSaveReqVO.model_validate(
        {**_base_payload(), "id": "101", "name": "关闭监控任务", "monitorTimeout": None}
    )
    await service.update_job(update_no_monitor)
    saved_def_no_monitor = service.native.save.await_args.args[0]
    assert saved_def_no_monitor.timeout_seconds == 900.0
    assert service.mapper.update_by_id.await_args.args[0].monitor_timeout is None

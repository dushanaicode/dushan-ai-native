from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from framework.common.exception.constants.global_error_code_constants import (
    GlobalErrorCodeConstants,
)
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from module_infra.controller.admin.job.vo.job.job_save_req_vo import JobSaveReqVO

pytestmark = pytest.mark.unit

EXPECTED_HANDLER_NAME_MSG = (
    "处理器名称须以小写字母开头，只能包含小写字母、数字和 _ . : -，最长 128 个字符"
)


@pytest.fixture
def payload():
    """构造真实保存 VO 的最小请求。"""
    return {
        "name": "测试任务",
        "handlerName": "infra.job.log.clean",
        "cronExpression": "0 0 * * *",
        "retryCount": 0,
        "retryInterval": 0,
    }


@pytest.mark.parametrize(
    "handler_name",
    [
        "e2er2pNonExistentHandler_2751",
        "e2er2nNonExistentHandler",
        "SysJob",
        "infra.Job",
        "1job",
        "0.handler",
        "a" * 129,
        "infra job",
        " infra.job",
        "infra.job ",
        " ",
        "infra/job",
        "_job",
        ".job",
        "infra.job\n",
    ],
)
def test_job_save_vo_rejects_invalid_handler_name(payload, handler_name):
    """大写、数字开头、超长、含空格或非法字符的处理器名在 VO 层即被拒绝并返回对应校验键。"""
    with pytest.raises(ValidationError) as exc_info:
        JobSaveReqVO.model_validate({**payload, "handlerName": handler_name})
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("handlerName",)
    assert errors[0]["type"] == "validation.infra.job.handler_invalid"


@pytest.mark.parametrize("handler_name", [None, ""])
def test_job_save_vo_rejects_empty_handler_name(payload, handler_name):
    """空处理器名使用独立的必填提示。"""
    with pytest.raises(ValidationError) as exc_info:
        JobSaveReqVO.model_validate({**payload, "handlerName": handler_name})
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("handlerName",)
    assert errors[0]["type"] == "validation.infra.job.handler_required"


@pytest.mark.parametrize(
    "handler_name",
    [
        "a",
        "infra.job.log.clean",
        "mq.outbox.dispatch",
        "a_b.c:d-0",
        "a" * 128,
    ],
)
def test_job_save_vo_accepts_valid_handler_name(payload, handler_name):
    """符合 JobDefinition.handler_key 规则的处理器名通过 VO 校验。"""
    vo = JobSaveReqVO.model_validate({**payload, "handlerName": handler_name})
    assert vo.handler_name == handler_name


def test_job_save_vo_example_uses_valid_registered_handler_name(payload):
    """VO 示例值使用合规的已注册处理器名，自身可通过校验。"""
    example = JobSaveReqVO.model_config["json_schema_extra"]["examples"][0]
    assert example["handlerName"] == "infra.job.log.clean"
    vo = JobSaveReqVO.model_validate({**payload, "handlerName": example["handlerName"]})
    assert vo.handler_name == "infra.job.log.clean"


@pytest.mark.parametrize(
    "handler_name",
    ["e2er2pNonExistentHandler_2751", "1job", "a" * 129, "infra job"],
)
@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("zh-CN", EXPECTED_HANDLER_NAME_MSG),
        (
            "en-US",
            (
                "Handler names must start with a lowercase letter and be at most 128 characters "
                "long. Use only lowercase letters, digits, underscores, periods, colons or hyphens."
            ),
        ),
    ],
)
async def test_job_save_http_returns_validation_error_not_500(
    infra_translator, payload, handler_name, locale, expected
):
    """HTTP 接口收到非法处理器名时返回字段级参数校验错误，不返回 500 系统异常。"""
    app = FastAPI()
    GlobalExceptionHandler(translator=infra_translator).register(app)
    save = Mock()

    @app.post("/infra/job/create")
    async def create(request: JobSaveReqVO):
        save(request)
        return {"code": 0}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/infra/job/create",
            json={**payload, "handlerName": handler_name},
            headers={"Accept-Language": locale},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code
    assert body["code"] != GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR.code
    assert body["error"]["fields"] == [{"field": "handlerName", "message": expected}]
    save.assert_not_called()

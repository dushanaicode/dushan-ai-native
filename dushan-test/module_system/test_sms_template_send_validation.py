import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.public import Result
from module_system.controller.admin.sms.vo.template.sms_template_send_req_vo import (
    SmsTemplateSendReqVO,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "mobile",
    ["12345", "10012345678", "138001380001", "abc", "+8613800138000"],
)
def test_sms_template_send_vo_rejects_invalid_mobile(mobile):
    """非法手机号在请求 VO 校验阶段即被拒绝，并返回中文提示。"""
    with pytest.raises(ValidationError) as exc_info:
        SmsTemplateSendReqVO.model_validate(
            {"mobile": mobile, "templateCode": "test_01", "templateParams": {}}
        )
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("mobile",)
    assert errors[0]["type"] == "validation.system.mobile_invalid"
    assert "手机号格式不正确" in errors[0]["msg"]


@pytest.mark.parametrize("mobile", [None, ""])
def test_sms_template_send_vo_rejects_empty_mobile(mobile):
    """手机号为空时返回中文非空提示。"""
    with pytest.raises(ValidationError) as exc_info:
        SmsTemplateSendReqVO.model_validate(
            {"mobile": mobile, "templateCode": "test_01", "templateParams": {}}
        )
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("mobile",)
    assert "手机号不能为空" in errors[0]["msg"]


def test_sms_template_send_vo_accepts_valid_mobile():
    """合法中国大陆手机号通过校验。"""
    vo = SmsTemplateSendReqVO.model_validate(
        {"mobile": "13800138000", "templateCode": "test_01", "templateParams": {"code": "1234"}}
    )
    assert vo.mobile == "13800138000"


async def test_sms_template_send_http_returns_field_level_422_on_invalid_mobile():
    """HTTP 接口收到非法手机号时返回字段级 422 而非系统异常。"""
    app = FastAPI()
    GlobalExceptionHandler().register(app)

    @app.post("/sms/template/send-sms")
    async def send_endpoint(req_vo: SmsTemplateSendReqVO) -> Result[bool]:
        return Result.success(data=True)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.post(
            "/sms/template/send-sms",
            json={"mobile": "12345", "templateCode": "test_01", "templateParams": {}},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["code"] == 422
        assert body["error"]["fields"] == [{"field": "mobile", "message": "手机号格式不正确"}]

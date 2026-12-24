import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.public import Result
from module_system.controller.admin.notification.vo.notice.notice_save_req_vo import (
    NoticeSaveReqVO,
)

pytestmark = pytest.mark.unit


def _base_payload(**overrides):
    payload = {
        "title": "系统升级通知",
        "type": 1,
        "userType": 1,
        "channels": ["INTERNAL"],
        "content": "<p>通知正文</p>",
        "publisher": "渡山管理员",
        "status": 1,
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize("publisher", [None, "", "   "])
def test_notice_save_vo_rejects_empty_or_blank_publisher(publisher):
    """发布人为空或纯空白时，模型校验拒绝并返回中文提示。"""
    with pytest.raises(ValidationError) as exc_info:
        NoticeSaveReqVO.model_validate(_base_payload(publisher=publisher))
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("publisher",)
    assert errors[0]["type"] == "validation.system.publisher_required"
    assert "发布人不能为空" in errors[0]["msg"]


def test_notice_save_vo_rejects_missing_publisher():
    """请求缺少 publisher 字段时，模型校验拒绝。"""
    payload = _base_payload()
    payload.pop("publisher")
    with pytest.raises(ValidationError) as exc_info:
        NoticeSaveReqVO.model_validate(payload)
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("publisher",)


def test_notice_save_vo_rejects_publisher_exceeding_max_length():
    """发布人长度超过 64 个字符时，模型校验拒绝并返回中文提示。"""
    with pytest.raises(ValidationError) as exc_info:
        NoticeSaveReqVO.model_validate(_base_payload(publisher="发" * 65))
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("publisher",)
    assert errors[0]["type"] == "validation.system.publisher_length"
    assert "发布人不能超过64个字符" in errors[0]["msg"]


def test_notice_save_vo_accepts_valid_publisher():
    """合法发布人通过校验。"""
    vo = NoticeSaveReqVO.model_validate(_base_payload(publisher="发" * 64))
    assert vo.publisher == "发" * 64


async def test_notice_save_http_rejects_empty_publisher_with_chinese_422():
    """HTTP 创建与修改通知接口在发布人缺失或为空时返回字段级中文 422。"""
    app = FastAPI()
    GlobalExceptionHandler().register(app)

    @app.post("/notification/create")
    async def create_endpoint(req_vo: NoticeSaveReqVO) -> Result[bool]:
        return Result.success(data=True)

    @app.put("/notification/update")
    async def update_endpoint(req_vo: NoticeSaveReqVO) -> Result[bool]:
        return Result.success(data=True)

    missing_payload = _base_payload()
    missing_payload.pop("publisher")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        for method, path in (("POST", "/notification/create"), ("PUT", "/notification/update")):
            empty_resp = await client.request(method, path, json=_base_payload(publisher=""))
            assert empty_resp.status_code == 200
            empty_body = empty_resp.json()
            assert empty_body["code"] == 422
            assert empty_body["error"]["fields"] == [
                {"field": "publisher", "message": "发布人不能为空"}
            ]

            missing_resp = await client.request(method, path, json=missing_payload)
            assert missing_resp.status_code == 200
            missing_body = missing_resp.json()
            assert missing_body["code"] == 422
            assert missing_body["error"]["fields"] == [
                {"field": "publisher", "message": "此项为必填项"}
            ]

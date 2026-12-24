from inspect import signature
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.params import Query as QueryParam
from httpx import ASGITransport, AsyncClient

from framework.common.page import PageResult
from framework.starter_web.exception.error_log_recorder import ErrorLogRecorder
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from module_infra.controller.admin.online.online_controller import (
    OnlineController,
    online_controller,
)
from module_infra.controller.admin.online.vo.online_info_req_vo import OnlineInfoReqVO

pytestmark = pytest.mark.unit


def _build_online_app():
    error_writer = AsyncMock()
    app = FastAPI()
    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = None
    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
    GlobalExceptionHandler(
        error_recorder=ErrorLogRecorder(error_writer),
        debug=False,
    ).register(app)
    app.include_router(online_controller)

    service = SimpleNamespace(get_online_list=AsyncMock(return_value=[]))
    paginator = SimpleNamespace(paginate_list=lambda items, page_req: PageResult(items=[], total=0))
    params = signature(OnlineController.get_monitor_online_list).parameters
    app.dependency_overrides[params["online_service"].default.dependency] = lambda: service
    app.dependency_overrides[params["paginator"].default.dependency] = lambda: paginator
    return app, service, error_writer


def test_online_list_binds_query_model_and_exposes_openapi_parameters():
    """在线用户分页接口使用 Query() 绑定请求模型，并在 OpenAPI 声明查询参数。"""
    params = signature(OnlineController.get_monitor_online_list).parameters
    assert "page_req_vo" in params
    assert params["page_req_vo"].annotation is OnlineInfoReqVO
    assert isinstance(params["page_req_vo"].default, QueryParam)
    assert "request" not in params

    app, _, _ = _build_online_app()
    openapi_params = {
        param["name"] for param in app.openapi()["paths"]["/online/list"]["get"]["parameters"]
    }
    assert {"page", "pageSize", "userName", "ipaddr"} <= openapi_params


async def test_online_list_invalid_query_returns_422_without_error_log():
    """在线用户列表收到非法分页参数时返回 422 字段错误，不写错误日志。"""
    app, service, error_writer = _build_online_app()
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        response = await client.get("/online/list", params={"page": "abc"})

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 422, body
    assert [item["field"] for item in body["error"]["fields"]] == ["page"]
    error_writer.assert_not_awaited()
    service.get_online_list.assert_not_awaited()

from contextlib import asynccontextmanager
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, Query
from httpx import ASGITransport, AsyncClient

from fixtures.public_web_app import create_public_app
from framework.common.exception import IllegalArgumentException
from framework.starter_logging.context.log_context import LogContext
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.access_log_middleware import AccessLogMiddleware
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.middleware.web_exception_middleware import WebExceptionMiddleware
from framework.starter_web.routing.web_route import WebRoute

pytestmark = pytest.mark.unit


def test_starter_server_wraps_access_log_outside_web_exception(config_dir):
    """StarterServer 中间件栈将 AccessLogMiddleware 放在 WebExceptionMiddleware 外层。"""
    app = create_public_app(base_dir=config_dir(), environ={}, steps=())
    classes = [item.cls for item in app.user_middleware]
    # FastAPI user_middleware 索引越小越靠外层。
    assert classes.index(AccessLogMiddleware) < classes.index(WebExceptionMiddleware)


async def test_starter_server_records_access_log_on_unhandled_500(config_dir, monkeypatch):
    """真实 StarterServer 装配下，未捕获 500 异常请求也写入访问日志。"""
    records = []

    async def run_isolated(writer, record):
        await writer(record)

    app = create_public_app(base_dir=config_dir(), environ={}, steps=())

    @app.get("/boom-500")
    async def boom_500():
        raise RuntimeError("unhandled boom")

    async with app.router.lifespan_context(app):
        monkeypatch.setattr(
            app.state,
            "access_log_provider",
            SimpleNamespace(write=AsyncMock(side_effect=records.append)),
        )
        monkeypatch.setattr(
            app.state, "access_log_tasks", SimpleNamespace(run_isolated=run_isolated)
        )
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
        ) as client:
            response = await client.get("/boom-500")

    assert response.status_code == 200
    assert response.json()["code"] == 500
    assert len(records) == 1
    assert records[0].result_code == 500
    assert records[0].route == "/boom-500"


@pytest.mark.parametrize(
    ("path", "params", "expected_code"),
    [
        ("/bad-request", {}, 400),
        ("/validated", {"page": "abc"}, 422),
        ("/boom", {}, 500),
    ],
)
async def test_failed_requests_record_access_log_with_authenticated_user(
    path, params, expected_code
):
    """已登录用户触发 400、422、500 后，访问日志仍完整记录真实用户身份。"""
    records = []

    @asynccontextmanager
    async def guard(request):
        token = LogContext.bind_principal("42", "account")
        try:
            yield
        finally:
            LogContext.reset(token)

    async def run_isolated(writer, *args):
        await writer(*args)

    handler = GlobalExceptionHandler(debug=False)
    app = FastAPI()
    app.router.route_class = partial(WebRoute, access_guard=guard)
    app.state.web_logging_owner = "access-log-failure-test"
    app.state.web_trusted_proxies = ()
    app.state.access_log_provider = SimpleNamespace(write=AsyncMock(side_effect=records.append))
    app.state.access_log_tasks = SimpleNamespace(run_isolated=run_isolated)
    app.add_middleware(WebExceptionMiddleware, handler=handler, owner="access-log-failure-test")
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
    handler.register(app)

    @app.get("/bad-request")
    async def bad_request():
        raise IllegalArgumentException(msg="参数非法")

    @app.get("/validated")
    async def validated(page: int = Query()):
        return {"page": page}

    @app.get("/boom")
    async def boom():
        raise RuntimeError("unexpected failure")

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        response = await client.get(path, params=params)

    assert response.status_code == 200
    assert response.json()["code"] == expected_code
    assert len(records) == 1
    record = records[0]
    assert record.result_code == expected_code
    assert record.account_id == "42"
    assert record.trace_id != ""

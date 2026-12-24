from dataclasses import FrozenInstanceError, asdict
from unittest.mock import AsyncMock

import pytest
from starlette.requests import Request

from framework.common.exception.constants.global_error_code_constants import (
    GlobalErrorCodeConstants,
)
from framework.starter_logging.context.log_context import LogContext
from framework.starter_web.context.http_observation import HttpObservation
from framework.starter_web.exception.error_log_recorder import ErrorLogRecorder

pytestmark = pytest.mark.unit


async def test_error_record_normalizes_request_diagnostics_before_crossing_spi():
    """提供者只收到安全事实，身份来自观察快照，路由不含实际请求参数。"""
    writer = AsyncMock()
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/items/private-path",
            "query_string": b"token=private-query",
            "headers": [(b"user-agent", b"token=private-agent " + b"a" * 300)],
            "state": {
                "web_route_template": "/items/{item_id}",
                HttpObservation.KEY: HttpObservation(
                    log_context=LogContext(account_id="42", realm="account")
                ),
            },
        }
    )
    token = LogContext.begin_request("request-42")
    try:
        LogContext.bind_trace("trace-42", None)
        LogContext.set_client_ip("192.0.2.42")
        try:
            raise ValueError("password=private-error")
        except ValueError as error:
            await ErrorLogRecorder(writer).record(
                request, error, GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR, "token=private-msg"
            )
        assert LogContext.current().account_id is None
    finally:
        LogContext.reset(token)

    (record,) = writer.await_args.args
    assert record.trace_id == "trace-42"
    assert record.account_id == "42"
    assert (record.method, record.route) == ("POST", "/items/{item_id}")
    assert record.client_ip == "192.0.2.42"
    assert record.user_agent == "token=*** " + "a" * 190
    assert record.exception_name == "ValueError"
    assert record.exception_class_name == "builtins"
    assert record.exception_file_name.endswith("test_error_log_recorder.py")
    assert (
        record.exception_method_name
        == "test_error_record_normalizes_request_diagnostics_before_crossing_spi"
    )
    assert record.exception_line_number > 0
    assert record.exception_message == "token=***"
    assert record.result_code == 500
    assert "ValueError: password=***" in record.exception_stack_trace
    serialized = repr(asdict(record))
    for secret in (
        "private-path",
        "private-query",
        "private-agent",
        "private-error",
        "private-msg",
    ):
        assert secret not in serialized
    with pytest.raises(FrozenInstanceError):
        record.account_id = "other"


async def test_sensitive_error_projection_never_exposes_original_object_or_trace():
    """敏感异常先做安全快照，框架不向提供者交出原异常或堆栈引用。"""

    class SensitiveError(Exception):
        def __safe_diagnostic__(self):
            """模拟驱动异常提供的安全诊断副本。"""
            return RuntimeError("已脱敏的诊断")

    writer = AsyncMock()
    request = Request({"type": "http", "method": "GET", "path": "/failure", "headers": []})
    token = LogContext.begin_request("request-fallback")
    try:
        try:
            raise SensitiveError("opaque-private-driver")
        except SensitiveError as error:
            await ErrorLogRecorder(writer).record(
                request, error, GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR, "系统异常"
            )
    finally:
        LogContext.reset(token)

    (record,) = writer.await_args.args
    assert record.trace_id == "request-fallback"
    assert record.route == "<unmatched>"
    assert record.account_id is None
    assert record.realm is None
    assert record.client_ip == record.user_agent == ""
    assert record.exception_name == "RuntimeError"
    assert record.exception_stack_trace == "RuntimeError: 已脱敏的诊断\n"
    assert record.exception_file_name == record.exception_method_name == ""
    assert record.exception_line_number == 0
    assert "opaque-private-driver" not in repr(asdict(record))


async def test_error_record_propagates_member_domain():
    writer = AsyncMock()
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/app-api/member/auth/login",
            "headers": [],
            "state": {
                "web_route_template": "/app-api/member/auth/login",
                HttpObservation.KEY: HttpObservation(
                    log_context=LogContext(account_id="88", realm="account", domain="member")
                ),
            },
        }
    )
    token = LogContext.begin_request("request-member")
    try:
        try:
            raise RuntimeError("member-error")
        except RuntimeError as error:
            await ErrorLogRecorder(writer).record(
                request, error, GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR, "系统异常"
            )
    finally:
        LogContext.reset(token)

    (record,) = writer.await_args.args
    assert record.account_id == "88"
    assert record.domain == "member"
    assert record.realm == "account"


async def test_error_record_uses_route_template_and_unmatched_marker_without_raw_path():
    """普通 APIRoute 抛错记录路由模板，未匹配请求记录固定未匹配标记，不落原始动态路径。"""
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
    from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
    from framework.starter_web.middleware.web_exception_middleware import WebExceptionMiddleware
    from framework.starter_web.routing.route_trace import RouteTrace

    records = []
    app = FastAPI()
    handler = GlobalExceptionHandler(
        error_recorder=ErrorLogRecorder(AsyncMock(side_effect=records.append)),
        debug=False,
    )
    app.state.web_logging_owner = "error-route-template-test"
    app.state.web_trusted_proxies = ()
    app.add_middleware(WebExceptionMiddleware, handler=handler, owner="error-route-template-test")
    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
    handler.register(app)

    @app.get("/orders/{order_id}")
    async def fail_order(order_id: str):
        raise RuntimeError("boom")

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        response = await client.get("/orders/order-secret-99")

    assert response.json()["code"] == 500
    assert len(records) == 1
    assert records[0].route == "/orders/{order_id}"
    assert "order-secret-99" not in records[0].route

    unmatched_writer = AsyncMock()
    unmatched_request = Request(
        {"type": "http", "method": "GET", "path": "/missing/secret-404", "headers": []}
    )
    token = LogContext.begin_request("request-unmatched")
    try:
        await ErrorLogRecorder(unmatched_writer).record(
            unmatched_request,
            RuntimeError("unmatched-error"),
            GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR,
            "系统异常",
        )
    finally:
        LogContext.reset(token)

    (unmatched_record,) = unmatched_writer.await_args.args
    assert unmatched_record.route == RouteTrace.UNMATCHED
    assert "secret-404" not in unmatched_record.route


async def test_error_record_reports_context_error_and_skips_write_when_correlation_missing(
    monkeypatch,
):
    """错误日志缺少请求关联标识时报告上下文故障、拒绝写入空 trace_id 并恢复日志身份。"""
    from unittest.mock import Mock

    from framework.starter_web.exception import error_log_recorder

    writer = AsyncMock()
    log_warning = Mock()
    monkeypatch.setattr(error_log_recorder.logger, "warning", log_warning)
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/failure",
            "headers": [],
            "state": {
                HttpObservation.KEY: HttpObservation(
                    log_context=LogContext(account_id="client:42", realm="client", domain="admin")
                )
            },
        }
    )
    LogContext.clear()
    try:
        await ErrorLogRecorder(writer).record(
            request,
            RuntimeError("original"),
            GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR,
            "系统异常",
        )
        assert LogContext.current() == LogContext()
    finally:
        LogContext.clear()

    writer.assert_not_awaited()
    log_warning.assert_called_once()
    assert "错误日志上下文缺少请求关联标识" in log_warning.call_args.args[1]


async def test_error_record_propagates_client_realm_and_domain():
    """机器客户端错误日志透传可信 realm 与 domain。"""
    writer = AsyncMock()
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/client/secret-id",
            "headers": [],
            "state": {
                "web_route_template": "/client/{id}",
                HttpObservation.KEY: HttpObservation(
                    log_context=LogContext(
                        trace_id="trace-client-err",
                        account_id="client:42",
                        realm="client",
                        domain="admin",
                    )
                ),
            },
        }
    )
    LogContext.clear()
    try:
        await ErrorLogRecorder(writer).record(
            request,
            RuntimeError("client-error"),
            GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR,
            "系统异常",
        )
    finally:
        LogContext.clear()

    (record,) = writer.await_args.args
    assert (record.trace_id, record.route, record.account_id, record.domain, record.realm) == (
        "trace-client-err",
        "/client/{id}",
        "client:42",
        "admin",
        "client",
    )


async def test_error_record_preserves_request_id_when_outer_server_error_handles_500():
    """未挂载 WebExceptionMiddleware 时，外层 ServerErrorMiddleware 仍可通过 HttpObservation 关联请求 ID。"""
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
    from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware

    records = []
    app = FastAPI()
    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = None
    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
    GlobalExceptionHandler(
        error_recorder=ErrorLogRecorder(AsyncMock(side_effect=records.append)),
        debug=False,
    ).register(app)

    @app.get("/outer-crash/{item_id}")
    async def outer_crash(item_id: str):
        raise RuntimeError("boom")

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        resp = await client.get("/outer-crash/secret-token-99")

    assert resp.status_code == 200
    assert resp.json()["code"] == GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR.code
    assert len(records) == 1
    assert records[0].trace_id.strip() != ""
    assert records[0].route == "/outer-crash/{item_id}"


async def test_error_record_projects_internal_workload_context_as_anonymous_and_keeps_user_identity():
    """内部工作负载上下文在错误日志中按匿名调用方投影，同时不改变真实用户主体的域与领域。"""
    workload_writer = AsyncMock()
    workload_request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/public/login",
            "headers": [],
            "state": {
                "web_route_template": "/public/login",
                HttpObservation.KEY: HttpObservation(
                    log_context=LogContext(
                        trace_id="trace-public-err",
                        account_id=None,
                        realm="system",
                        domain="member",
                    )
                ),
            },
        }
    )
    user_writer = AsyncMock()
    user_request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/member/action",
            "headers": [],
            "state": {
                "web_route_template": "/member/action",
                HttpObservation.KEY: HttpObservation(
                    log_context=LogContext(
                        trace_id="trace-member-err",
                        account_id="202",
                        realm="account",
                        domain="member",
                    )
                ),
            },
        }
    )

    LogContext.clear()
    try:
        await ErrorLogRecorder(workload_writer).record(
            workload_request,
            RuntimeError("public-boom"),
            GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR,
            "系统异常",
        )
        await ErrorLogRecorder(user_writer).record(
            user_request,
            RuntimeError("member-boom"),
            GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR,
            "系统异常",
        )
    finally:
        LogContext.clear()

    (workload_record,) = workload_writer.await_args.args
    assert (workload_record.account_id, workload_record.domain, workload_record.realm) == (
        None,
        None,
        None,
    )
    (user_record,) = user_writer.await_args.args
    assert (user_record.account_id, user_record.domain, user_record.realm) == (
        "202",
        "member",
        "account",
    )

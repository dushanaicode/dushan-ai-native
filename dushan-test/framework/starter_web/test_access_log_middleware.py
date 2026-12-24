from dataclasses import asdict
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from starlette.requests import HTTPConnection

from framework.starter_logging.context.log_context import LogContext
from framework.starter_web.context.http_observation import HttpObservation
from framework.starter_web.context.request_context import RequestContext
from framework.starter_web.middleware import access_log_middleware, request_context_middleware
from framework.starter_web.middleware.access_log_middleware import AccessLogMiddleware
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.routing.access_log_policy import AccessLogPolicy
from framework.starter_web.routing.operate_type_enum import OperateTypeEnum


@pytest.fixture
def logged_request():
    provider = SimpleNamespace(write=AsyncMock())

    async def run_isolated(writer, record):
        await writer(record)

    tasks = SimpleNamespace(run_isolated=AsyncMock(side_effect=run_isolated))

    async def endpoint(scope, receive, send):
        token = LogContext.begin_request("request-id")
        try:
            LogContext.bind_trace("trace-id", "span-id")
            LogContext.set_principal("42", "account", "admin")
            LogContext.set_client_ip("192.0.2.10")
            await send({"type": "http.response.start", "status": 201, "headers": []})
            await send({"type": "http.response.body", "body": b"first", "more_body": True})
            await send({"type": "http.response.body", "body": b"last", "more_body": False})
        finally:
            LogContext.reset(token)

    scope = {
        "type": "http",
        "app": SimpleNamespace(
            state=SimpleNamespace(access_log_provider=provider, access_log_tasks=tasks)
        ),
        "endpoint": endpoint,
        "method": "POST",
        "path": "/items/path-secret",
        "headers": [(b"user-agent", b"token=agent-secret " + b"a" * 300)],
        "state": {"web_route_template": "/items/{item_id}"},
    }
    with RequestContext.bind(HTTPConnection(scope), "request-id", "192.0.2.10"):
        yield SimpleNamespace(
            scope=scope,
            receive=AsyncMock(),
            send=AsyncMock(),
            provider=provider,
            tasks=tasks,
            endpoint=endpoint,
            middleware=AccessLogMiddleware(endpoint),
        )


@pytest.fixture
def request_log_pair(logged_request, monkeypatch):
    request = logged_request
    request.scope["scheme"] = "http"
    request.scope["app"].state.web_trusted_proxies = ()
    request.scope["app"].state.web_logging_owner = "operation-type-test"
    request.middleware = RequestContextMiddleware(request.middleware, access_log_enabled=True)
    request.log_info = Mock()
    monkeypatch.setattr(request_context_middleware.logger, "info", request.log_info)
    return request


@pytest.mark.parametrize("policy", [None, AccessLogPolicy(enabled=True)])
@pytest.mark.parametrize(
    ("method", "expected"),
    [
        ("GET", 1),
        ("POST", 2),
        ("PUT", 3),
        ("PATCH", 3),
        ("DELETE", 4),
        ("HEAD", 0),
        ("OPTIONS", 0),
        ("TRACE", 0),
        ("CONNECT", 0),
        ("REPORT", 0),
    ],
)
async def test_default_operation_type_matches_in_both_logs(
    request_log_pair, policy, method, expected
):
    request = request_log_pair
    request.scope["method"] = method
    if policy is not None:
        policy(request.endpoint)

    await request.middleware(request.scope, request.receive, request.send)

    request.provider.write.assert_awaited_once()
    request.log_info.assert_called_once()
    assert request.provider.write.await_args.args[0].operate_type == expected
    assert request.log_info.call_args.args[-1] == expected


@pytest.mark.parametrize(
    ("operate_type", "expected"),
    [(OperateTypeEnum.OTHER, 0), (OperateTypeEnum.EXPORT, 5), (OperateTypeEnum.IMPORT, 6)],
)
async def test_explicit_operation_type_overrides_method_in_both_logs(
    request_log_pair, operate_type, expected
):
    request = request_log_pair
    AccessLogPolicy(enabled=True, operate_type=operate_type)(request.endpoint)

    await request.middleware(request.scope, request.receive, request.send)

    assert request.provider.write.await_args.args[0].operate_type == expected
    assert request.log_info.call_args.args[-1] == expected


async def test_no_provider_passes_through_without_observation(monkeypatch):
    app, receive, send = AsyncMock(), AsyncMock(), AsyncMock()
    tasks = SimpleNamespace(run_isolated=AsyncMock())
    scope = {
        "type": "http",
        "app": SimpleNamespace(
            state=SimpleNamespace(access_log_provider=None, access_log_tasks=tasks)
        ),
    }
    timer = Mock(side_effect=AssertionError("未绑定时不应记录计时"))
    monkeypatch.setattr(access_log_middleware, "perf_counter", timer)

    await AccessLogMiddleware(app)(scope, receive, send)

    app.assert_awaited_once_with(scope, receive, send)
    tasks.run_isolated.assert_not_awaited()
    timer.assert_not_called()


@pytest.mark.parametrize("business_code", [None, 0, 604])
async def test_provider_writes_one_record_per_request(logged_request, monkeypatch, business_code):
    request = logged_request
    AccessLogPolicy(
        enabled=True,
        operate_module="items",
        operate_name="新增条目",
        operate_type=OperateTypeEnum.CREATE,
    )(request.endpoint)
    request.scope["state"][HttpObservation.KEY] = HttpObservation(business_code=business_code)
    ticks = iter([1.0, 1.125, 2.0, 2.25])
    monkeypatch.setattr(access_log_middleware, "perf_counter", lambda: next(ticks))
    before = datetime.now(timezone.utc).replace(tzinfo=None)
    context = LogContext.current()

    await request.middleware(request.scope, request.receive, request.send)
    await request.middleware(request.scope, request.receive, request.send)

    after = datetime.now(timezone.utc).replace(tzinfo=None)
    assert request.provider.write.await_count == request.tasks.run_isolated.await_count == 2
    assert request.send.await_count == 6
    assert LogContext.current() == context
    for index, call in enumerate(request.provider.write.await_args_list):
        record = call.args[0]
        request.tasks.run_isolated.assert_any_await(request.provider.write, record)
        assert before <= record.begin_time <= record.end_time <= after
        assert asdict(record) == {
            "trace_id": "trace-id",
            "account_id": "42",
            "method": "POST",
            "route": "/items/{item_id}",
            "client_ip": "192.0.2.10",
            "user_agent": "token=*** " + "a" * 190,
            "operate_module": "items",
            "operate_name": "新增条目",
            "operate_type": 2,
            "begin_time": record.begin_time,
            "end_time": record.end_time,
            "duration_ms": [125, 250][index],
            "result_code": 201 if business_code is None else business_code,
            "domain": "admin",
            "realm": "account",
        }


async def test_provider_propagates_member_domain(logged_request):
    request = logged_request
    request.scope["state"][HttpObservation.KEY] = HttpObservation(
        business_code=0,
        log_context=LogContext(
            trace_id="trace-member",
            account_id="99",
            realm="account",
            domain="member",
        ),
    )

    await request.middleware(request.scope, request.receive, request.send)

    (record,) = request.provider.write.await_args.args
    assert record.account_id == "99"
    assert record.domain == "member"
    assert record.realm == "account"


async def test_disabled_policy_does_not_write(logged_request):
    request = logged_request
    AccessLogPolicy(enabled=False)(request.endpoint)

    await request.middleware(request.scope, request.receive, request.send)

    assert request.send.await_count == 3
    request.tasks.run_isolated.assert_not_awaited()
    request.provider.write.assert_not_awaited()


@pytest.mark.parametrize("scope_type", ["websocket", "lifespan"])
async def test_non_http_passes_through(scope_type):
    app, receive, send = AsyncMock(), AsyncMock(), AsyncMock()
    scope = {"type": scope_type}

    await AccessLogMiddleware(app)(scope, receive, send)

    app.assert_awaited_once_with(scope, receive, send)


async def test_provider_failure_logs_only_exception_type(logged_request, monkeypatch):
    request = logged_request
    request.provider.write.side_effect = RuntimeError("private-error-detail")
    log_error = Mock()
    monkeypatch.setattr(access_log_middleware.logger, "error", log_error)

    await request.middleware(request.scope, request.receive, request.send)

    assert request.send.await_count == 3
    assert request.provider.write.await_count == request.tasks.run_isolated.await_count == 1
    log_error.assert_called_once_with("访问日志写入失败: {}", "RuntimeError")


@pytest.mark.parametrize("client_ip", [None, "2001:db8::1"])
async def test_access_metadata_uses_request_context_contract(logged_request, client_ip):
    """访问日志使用可信请求地址与首个 UA，保留缺失值和脱敏限制。"""
    request = logged_request
    request.scope["headers"] = [
        (b"user-agent", b"token=private-agent"),
        (b"user-agent", b"ignored-duplicate-agent"),
        (b"x-forwarded-for", b"203.0.113.99"),
    ]
    with RequestContext.bind(HTTPConnection(request.scope), "request-id", client_ip):
        await request.middleware(request.scope, request.receive, request.send)

    (record,) = request.provider.write.await_args.args
    assert record.client_ip == ("" if client_ip is None else client_ip)
    assert record.user_agent == "token=***"


async def test_downstream_exception_propagates_without_writing(logged_request):
    request = logged_request
    app = AsyncMock(side_effect=RuntimeError("downstream-failed"))

    with pytest.raises(RuntimeError, match="downstream-failed"):
        await AccessLogMiddleware(app)(request.scope, request.receive, request.send)

    request.tasks.run_isolated.assert_not_awaited()
    request.provider.write.assert_not_awaited()


async def test_access_log_uses_api_route_template_and_unmatched_marker_without_raw_path():
    """普通 APIRoute、405 方法不允许和 404 未匹配请求均只投影路由模板或未匹配标记，不落原始路径段。"""
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
    from framework.starter_web.middleware.web_exception_middleware import WebExceptionMiddleware
    from framework.starter_web.routing.route_trace import RouteTrace

    records = []

    async def run_isolated(writer, record):
        await writer(record)

    app = FastAPI()
    handler = GlobalExceptionHandler(debug=False)
    app.state.web_logging_owner = "route-template-test"
    app.state.web_trusted_proxies = ()
    app.state.access_log_provider = SimpleNamespace(write=AsyncMock(side_effect=records.append))
    app.state.access_log_tasks = SimpleNamespace(run_isolated=run_isolated)
    app.add_middleware(WebExceptionMiddleware, handler=handler, owner="route-template-test")
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
    handler.register(app)

    @app.get("/items/{item_id}")
    async def get_item(item_id: str):
        return {"ok": True}

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        ok_resp = await client.get("/items/path-secret-200")
        not_allowed_resp = await client.post("/items/path-secret-405")
        not_found_resp = await client.get("/missing/path-secret-404")

    assert ok_resp.status_code == 200
    assert not_allowed_resp.json()["code"] == 405
    assert not_found_resp.json()["code"] == 404
    assert [record.route for record in records] == [
        "/items/{item_id}",
        "/items/{item_id}",
        RouteTrace.UNMATCHED,
    ]
    for record in records:
        assert "path-secret" not in record.route


@pytest.mark.parametrize(
    ("trace_id", "request_id"),
    [(None, None), ("", ""), ("   ", "  ")],
)
async def test_access_log_reports_context_error_and_skips_write_when_correlation_missing(
    monkeypatch, trace_id, request_id
):
    """请求关联标识全部缺失时报告日志上下文错误且不写空 trace_id，不改变已发送响应。"""
    provider = SimpleNamespace(write=AsyncMock())
    tasks = SimpleNamespace(run_isolated=AsyncMock())
    log_error = Mock()
    monkeypatch.setattr(access_log_middleware.logger, "error", log_error)

    async def endpoint(scope, receive, send):
        token = LogContext.bind_trace(trace_id, None)
        try:
            if request_id is not None:
                req_token = LogContext.begin_request(request_id)
                try:
                    LogContext.bind_trace(trace_id, None)
                    await send({"type": "http.response.start", "status": 200, "headers": []})
                    await send({"type": "http.response.body", "body": b"ok", "more_body": False})
                finally:
                    LogContext.reset(req_token)
            else:
                await send({"type": "http.response.start", "status": 200, "headers": []})
                await send({"type": "http.response.body", "body": b"ok", "more_body": False})
        finally:
            LogContext.reset(token)

    scope = {
        "type": "http",
        "app": SimpleNamespace(
            state=SimpleNamespace(access_log_provider=provider, access_log_tasks=tasks)
        ),
        "endpoint": endpoint,
        "method": "GET",
        "path": "/items/secret",
        "headers": [],
        "state": {},
    }
    send = AsyncMock()
    LogContext.clear()
    try:
        with RequestContext.bind(HTTPConnection(scope), "unused", "192.0.2.1"):
            await AccessLogMiddleware(endpoint)(scope, AsyncMock(), send)
    finally:
        LogContext.clear()

    assert send.await_count == 2
    tasks.run_isolated.assert_not_awaited()
    provider.write.assert_not_awaited()
    log_error.assert_called_once()
    assert "访问日志上下文错误" in log_error.call_args.args[0]


async def test_access_log_propagates_client_realm_to_record(logged_request):
    """机器客户端会话在访问日志中透传可信 client 领域。"""
    request = logged_request
    request.scope["state"][HttpObservation.KEY] = HttpObservation(
        business_code=1004007,
        log_context=LogContext(
            trace_id="trace-client",
            account_id="client:42",
            realm="client",
            domain="admin",
        ),
    )

    await request.middleware(request.scope, request.receive, request.send)

    (record,) = request.provider.write.await_args.args
    assert (record.account_id, record.domain, record.realm) == ("client:42", "admin", "client")


async def test_access_log_projects_internal_workload_context_as_anonymous_and_keeps_user_identity(
    logged_request,
):
    """内部工作负载上下文按匿名调用方投影（不带域与领域），真实登录用户仍保留原域与领域。"""
    request = logged_request
    request.scope["state"][HttpObservation.KEY] = HttpObservation(
        business_code=0,
        log_context=LogContext(
            trace_id="trace-public-workload",
            account_id=None,
            realm="system",
            domain="admin",
        ),
    )

    await request.middleware(request.scope, request.receive, request.send)

    (workload_record,) = request.provider.write.await_args.args
    assert (workload_record.account_id, workload_record.domain, workload_record.realm) == (
        None,
        None,
        None,
    )

    request.provider.write.reset_mock()
    request.scope["state"][HttpObservation.KEY] = HttpObservation(
        business_code=0,
        log_context=LogContext(
            trace_id="trace-real-user",
            account_id="101",
            realm="account",
            domain="member",
        ),
    )

    await request.middleware(request.scope, request.receive, request.send)

    (user_record,) = request.provider.write.await_args.args
    assert (user_record.account_id, user_record.domain, user_record.realm) == (
        "101",
        "member",
        "account",
    )

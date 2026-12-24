from asyncio import CancelledError
from contextlib import asynccontextmanager, nullcontext
from datetime import datetime
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from starlette.background import BackgroundTask
from starlette.responses import PlainTextResponse, StreamingResponse

from framework.common.enums import UserTypeEnum
from framework.common.exception import IllegalArgumentException
from framework.common.exception.constants.global_error_code_constants import (
    GlobalErrorCodeConstants,
)
from framework.starter_logging.context.log_context import LogContext
from framework.starter_web.context.access_log_record import AccessLogRecord
from framework.starter_web.context.error_log_record import ErrorLogRecord
from framework.starter_web.context.http_observation import HttpObservation
from framework.starter_web.exception.error_log_recorder import ErrorLogRecorder
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.access_log_middleware import AccessLogMiddleware
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.middleware.web_exception_middleware import WebExceptionMiddleware
from framework.starter_web.routing.web_route import WebRoute
from module_infra.service.logger.api_error_log_service_impl import ApiErrorLogServiceImpl
from module_infra.spi.logger.api_access_log_service_provider_adapter import (
    ApiAccessLogServiceProviderAdapter,
)
from module_infra.spi.logger.api_error_log_service_provider_adapter import (
    ApiErrorLogServiceProviderAdapter,
)


@pytest.mark.parametrize(
    ("account_id", "realm", "domain", "expected_identity"),
    [
        ("42", "account", "admin", (42, UserTypeEnum.ADMIN.code)),
        ("42", "account", "member", (42, UserTypeEnum.MEMBER.code)),
        ("client:42", "client", "admin", (42, UserTypeEnum.CLIENT.code)),
        ("42", "client", "admin", (42, UserTypeEnum.CLIENT.code)),
        (None, None, None, (None, 0)),
    ],
)
@pytest.mark.parametrize("failure_phase", ["endpoint", "stream", "background"])
async def test_error_log_keeps_request_identity_after_guard_exits(
    account_id, realm, domain, expected_identity, failure_phase
):
    error_rows = []
    access_rows = []
    guard_exited = []
    write_capabilities = []

    @asynccontextmanager
    async def guard(request):
        token = LogContext.bind_principal(account_id, realm, domain)
        try:
            yield
        finally:
            LogContext.reset(token)
            guard_exited.append(True)

    @asynccontextmanager
    async def workload_scope(code):
        write_capabilities.append(code)
        yield

    async def run_isolated(writer, *args):
        await writer(*args)

    async def insert(row):
        assert len(guard_exited) == 2
        error_rows.append(row)

    service = ApiErrorLogServiceImpl()
    service.api_error_log_mapper = SimpleNamespace(insert=AsyncMock(side_effect=insert))
    service.workloads = SimpleNamespace(scope=workload_scope)
    service.database = SimpleNamespace(scope=nullcontext)
    adapter = ApiErrorLogServiceProviderAdapter()
    adapter.service = service
    adapter.settings = SimpleNamespace(application_id="identity-test")
    adapter.tasks = SimpleNamespace(run_isolated=run_isolated)
    handler = GlobalExceptionHandler(error_recorder=ErrorLogRecorder(adapter.write))

    access_adapter = ApiAccessLogServiceProviderAdapter()
    access_adapter.service = SimpleNamespace(
        create_api_access_log=AsyncMock(side_effect=access_rows.append)
    )
    access_adapter.settings = adapter.settings
    app = FastAPI()
    app.router.route_class = partial(WebRoute, access_guard=guard)
    app.state.web_logging_owner = "identity-test"
    app.state.web_trusted_proxies = ()
    app.state.access_log_provider = access_adapter
    app.state.access_log_tasks = SimpleNamespace(run_isolated=run_isolated)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(WebExceptionMiddleware, handler=handler, owner="identity-test")
    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
    handler.register(app)

    async def fail():
        raise RuntimeError("request failed")

    @app.get("/failure")
    async def failure():
        if failure_phase == "endpoint":
            await fail()
        if failure_phase == "background":
            return PlainTextResponse("ok", background=BackgroundTask(fail))

        async def chunks():
            yield b"first"
            await fail()

        return StreamingResponse(chunks())

    @app.get("/success")
    async def success():
        return {"ok": True}

    previous_context = LogContext.current()
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        assert (await client.get("/success")).status_code == 200
        response = await client.get("/failure")

    if failure_phase == "endpoint":
        assert response.json()["code"] == 500
    assert len(error_rows) == 1
    row = error_rows[0]
    assert (row.user_id, row.user_type) == expected_identity
    assert (access_rows[0].user_id, access_rows[0].user_type) == expected_identity
    assert write_capabilities == ["infra.log.write"]
    assert row.request_url == "/failure"
    assert row.application_name == "identity-test"
    assert access_rows[0].application_name == row.application_name
    assert LogContext.current() == previous_context


@pytest.mark.parametrize(
    ("account_id", "domain", "realm"),
    [
        ("42", None, "account"),
        (0, None, "account"),
        ("42", "admin", None),
        ("42", "member", None),
        ("client:42", "admin", None),
        ("42", "unknown", "account"),
        ("42", "", "account"),
        ("42", "admin", "unknown"),
        ("42", "admin", "system"),
        ("42", "admin", ""),
        (None, "admin", None),
        (None, "member", None),
        (None, None, "account"),
        (None, None, "client"),
        (None, "admin", "account"),
        ("client:42", "admin", "account"),
        ("client:42", "member", "account"),
        ("client:42", "member", "client"),
        ("client:42", None, "client"),
        ("42", "member", "client"),
        ("0", "admin", "client"),
        (0, "admin", "client"),
        ("client:", "admin", "client"),
        ("client:0", "admin", "client"),
        ("client:01", "admin", "client"),
        ("client:abc", "admin", "client"),
        ("client:-1", "admin", "client"),
        ("client: 42", "admin", "client"),
        ("", "admin", "account"),
        ("abc", "admin", "account"),
        ("01", "admin", "account"),
        (" 42 ", "admin", "account"),
        (-1, "admin", "account"),
        (True, "admin", "account"),
    ],
)
async def test_log_adapters_reject_unknown_domain_and_invalid_subject_identities(
    account_id, domain, realm
):
    """访问与错误日志适配器显式校验认证域、主体领域和主体编号，拒绝缺域、缺领域、未知域与身份矛盾。"""
    now = datetime(2026, 12, 13, 8, 0)
    access_create = AsyncMock()
    access_adapter = ApiAccessLogServiceProviderAdapter()
    access_adapter.service = SimpleNamespace(create_api_access_log=access_create)
    access_adapter.settings = SimpleNamespace(application_id="identity-test")
    with pytest.raises(IllegalArgumentException):
        await access_adapter.write(
            AccessLogRecord(
                trace_id="trace-bad",
                account_id=account_id,
                method="GET",
                route="/items",
                client_ip="127.0.0.1",
                user_agent="agent",
                operate_module="items",
                operate_name="list",
                operate_type=1,
                begin_time=now,
                end_time=now,
                duration_ms=1,
                result_code=0,
                domain=domain,
                realm=realm,
            )
        )
    access_create.assert_not_awaited()

    error_create = AsyncMock()
    run_isolated = AsyncMock()
    error_adapter = ApiErrorLogServiceProviderAdapter()
    error_adapter.service = SimpleNamespace(create_api_error_log=error_create)
    error_adapter.settings = SimpleNamespace(application_id="identity-test")
    error_adapter.tasks = SimpleNamespace(run_isolated=run_isolated)
    with pytest.raises(IllegalArgumentException):
        await error_adapter.write(
            ErrorLogRecord(
                trace_id="trace-bad",
                account_id=account_id,
                method="GET",
                route="/items",
                client_ip="127.0.0.1",
                user_agent="agent",
                exception_time=now,
                exception_name="RuntimeError",
                exception_message="boom",
                exception_stack_trace="trace",
                exception_class_name="builtins",
                exception_file_name="x.py",
                exception_method_name="f",
                exception_line_number=1,
                result_code=500,
                domain=domain,
                realm=realm,
            )
        )
    run_isolated.assert_not_awaited()
    error_create.assert_not_awaited()


@pytest.mark.parametrize("failure_type", [RuntimeError, CancelledError])
async def test_error_log_writer_failure_restores_log_identity(failure_type):
    snapshot = LogContext(account_id="42", realm="account", domain="admin")
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/failure",
            "headers": [],
            "state": {HttpObservation.KEY: HttpObservation(log_context=snapshot)},
        }
    )
    req_token = LogContext.begin_request("request-restore")
    previous_context = LogContext.current()

    async def write(record):
        assert LogContext.current().account_id == "42"
        assert LogContext.current().domain == "admin"
        assert LogContext.current().realm == "account"
        assert record.account_id == "42"
        assert record.domain == "admin"
        assert record.realm == "account"
        raise failure_type("write interrupted")

    expected = pytest.raises(CancelledError) if failure_type is CancelledError else nullcontext()
    try:
        with expected:
            await ErrorLogRecorder(write).record(
                request,
                RuntimeError("original"),
                GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR,
                "异常",
            )
        assert LogContext.current() == previous_context
    finally:
        LogContext.reset(req_token)


async def test_public_route_with_workload_context_projects_anonymous_audit_and_keeps_real_user():
    """公开路由在工作负载上下文 (None, 'system', <域>) 下按匿名落访问与错误审计日志，真实登录用户保持原域与领域。"""
    from module_infra.spi.logger.log_subject_resolver import resolve_record_subject

    access_dtos = []
    error_dtos = []

    access_adapter = ApiAccessLogServiceProviderAdapter()
    access_adapter.service = SimpleNamespace(
        create_api_access_log=AsyncMock(side_effect=access_dtos.append)
    )
    access_adapter.settings = SimpleNamespace(application_id="dushan-test")

    async def run_isolated(writer, dto):
        await writer(dto)

    error_adapter = ApiErrorLogServiceProviderAdapter()
    error_adapter.service = SimpleNamespace(
        create_api_error_log=AsyncMock(side_effect=error_dtos.append)
    )
    error_adapter.settings = SimpleNamespace(application_id="dushan-test")
    error_adapter.tasks = SimpleNamespace(run_isolated=AsyncMock(side_effect=run_isolated))

    app = FastAPI()
    app.router.route_class = WebRoute
    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = "workload-audit-projection"
    app.state.access_log_provider = access_adapter
    app.state.access_log_tasks = SimpleNamespace(run_isolated=AsyncMock(side_effect=run_isolated))

    handler = GlobalExceptionHandler(error_recorder=ErrorLogRecorder(error_adapter.write))
    handler.register(app)
    app.add_middleware(WebExceptionMiddleware, handler=handler, owner=app.state.web_logging_owner)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestContextMiddleware, access_log_enabled=True)

    @app.post("/public/workload-ok")
    async def public_workload_ok(request: Request):
        LogContext.set_principal(None, "system", "admin")
        observation = HttpObservation.find(request.scope)
        assert observation is not None
        observation.log_context = LogContext.current()
        return {"ok": True}

    @app.post("/public/workload-fail")
    async def public_workload_fail(request: Request):
        LogContext.set_principal(None, "system", "member")
        observation = HttpObservation.find(request.scope)
        assert observation is not None
        observation.log_context = LogContext.current()
        raise RuntimeError("public-workload-crash")

    @app.get("/auth/admin-ok")
    async def auth_admin_ok(request: Request):
        LogContext.set_principal("101", "account", "admin")
        observation = HttpObservation.find(request.scope)
        assert observation is not None
        observation.log_context = LogContext.current()
        return {"ok": True}

    @app.get("/auth/member-fail")
    async def auth_member_fail(request: Request):
        LogContext.set_principal("202", "account", "member")
        observation = HttpObservation.find(request.scope)
        assert observation is not None
        observation.log_context = LogContext.current()
        raise RuntimeError("member-crash")

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        assert (await client.post("/public/workload-ok")).status_code == 200
        assert (await client.post("/public/workload-fail")).json()["code"] == 500
        assert (await client.get("/auth/admin-ok")).status_code == 200
        assert (await client.get("/auth/member-fail")).json()["code"] == 500

    assert [(dto.request_url, dto.user_id, dto.user_type) for dto in access_dtos] == [
        ("/public/workload-ok", None, 0),
        ("/public/workload-fail", None, 0),
        ("/auth/admin-ok", 101, UserTypeEnum.ADMIN.code),
        ("/auth/member-fail", 202, UserTypeEnum.MEMBER.code),
    ]
    assert [(dto.request_url, dto.user_id, dto.user_type) for dto in error_dtos] == [
        ("/public/workload-fail", None, 0),
        ("/auth/member-fail", 202, UserTypeEnum.MEMBER.code),
    ]

    # log_subject_resolver 本身仍严格拒绝匿名记录携带域或领域。
    with pytest.raises(IllegalArgumentException):
        resolve_record_subject(None, "admin", "system")
    with pytest.raises(IllegalArgumentException):
        resolve_record_subject(None, "admin", None)

import hmac

import httpx
from fastapi.routing import APIRoute
from pydantic import JsonValue, ValidationError
from starlette.datastructures import Headers
from starlette.routing import Match
from starlette.types import Message, Receive, Scope, Send

from framework.common.dates.date_utils import DateUtils
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.exception.registry.error_code_registry import ErrorCodeRegistry
from framework.starter_ai.public import AiErrorCodes, AiException, NormalizedCall, ToolResult
from framework.starter_database.public import SessionProvider
from framework.starter_di.public import ApplicationContext, Inject, framework
from framework.starter_i18n.public import I18nTranslator
from framework.starter_security.public import (
    LoginSession,
    OpaqueToken,
    SecurityContext,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
)
from framework.starter_web.public import RequestContext, Result
from module_ai.controller.admin.tool.vo.route_resp_vo import RouteRespVO
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.framework.tool.field_values import FieldValues
from module_ai.util.tool.argument_utils import ArgumentUtils
from module_ai.util.tool.result_utils import ResultUtils


@framework()
class RouteInvoker:
    """借用当前员工的已验证认证头。所有请求状态、依赖和事务都由原应用重新建立。"""

    security: SecurityContext = Inject()
    database: SessionProvider = Inject()
    codes: ErrorCodeRegistry = Inject()
    dates: DateUtils = Inject()
    translator: I18nTranslator = Inject()

    def employee(self) -> LoginSession:
        session = self.security.require()
        request = RequestContext.current()
        app = request.connection.app
        if (
            session.realm is not SecurityRealm.ACCOUNT
            or session.domain != "admin"
            or request.identity is None
            or request.identity.principal_id != session.account_id
            or app.state.application_context is not ApplicationContext.current()
            or app.state.security.context is not self.security
            or not session.family_id
        ):
            raise ServiceException(Errors.SESSION_CHANGED)
        return session

    def _headers(self, context: RequestContext) -> dict[str, str]:
        session = self.employee()
        source = context.connection.headers
        credentials = source.getlist("authorization")
        if len(credentials) != 1 or len(source.getlist("host")) != 1:
            raise ServiceException(Errors.SESSION_CHANGED)
        scheme, _, token = credentials[0].partition(" ")
        if scheme.casefold() != "bearer" or not hmac.compare_digest(
            OpaqueToken.digest(token), session.token_digest
        ):
            raise ServiceException(Errors.SESSION_CHANGED)
        headers = {
            "authorization": credentials[0],
            "host": source["host"],
            "user-agent": context.user_agent[:200],
        }
        if context.accept_language is not None:
            headers["accept-language"] = context.accept_language
        return headers

    @staticmethod
    def _check_target(app, scope: Scope, endpoint: APIRoute, call: NormalizedCall) -> None:
        for route in app.router.routes:
            match, child = route.matches(scope)
            if match is Match.FULL:
                if route is endpoint and {k: str(v) for k, v in child["path_params"].items()} == {
                    k: str(v) for k, v in call.path.items()
                }:
                    return
                break
        raise ServiceException(Errors.CATALOG_CHANGED)

    async def invoke(
        self,
        endpoint: APIRoute,
        detail: RouteRespVO,
        call: NormalizedCall,
        fields: list[str],
        limit: int,
        unknown_codes: tuple[int, ...],
    ) -> ToolResult:
        if self.database.in_transaction():
            raise ServiceException(Errors.UNSUPPORTED_ROUTE)
        context = RequestContext.current()
        app = context.connection.app
        headers = self._headers(context)
        client = (context.require_client_ip(), 0)
        path = endpoint.url_path_for(endpoint.name, **call.path)
        url = httpx.URL(
            scheme=context.connection.url.scheme,
            host=context.connection.url.hostname,
            port=context.connection.url.port,
            path=str(path),
        )
        request = httpx.Request(
            detail.method,
            url,
            params=call.query,
            headers={k: v.encode("latin1") for k, v in headers.items()},
            json=call.body,
        )
        request_id = None
        matched = completed = False
        failure = AiErrorCodes.TOOL_FAILED

        async def bounded_app(scope: Scope, receive: Receive, send: Send) -> None:
            nonlocal request_id, matched, completed, failure
            self._check_target(app, scope, endpoint, call)
            matched = True
            started = ended = False
            size = 0

            async def bounded_send(message: Message) -> None:
                nonlocal started, ended, size, failure
                if message["type"] == "http.response.start" and not started:
                    response_headers = Headers(raw=message["headers"])
                    media = response_headers.getlist("content-type")
                    if (
                        message["status"] != 200
                        or len(media) != 1
                        or media[0].partition(";")[0].strip().lower() != "application/json"
                        or "content-encoding" in response_headers
                        or "location" in response_headers
                    ):
                        raise AiException(failure)
                    started = True
                elif message["type"] == "http.response.body" and started and not ended:
                    size += len(message.get("body", b""))
                    if size > 256 * 1024:
                        failure = AiErrorCodes.RESULT_TOO_LARGE
                        raise AiException(failure)
                    ended = not message.get("more_body", False)
                else:
                    raise AiException(failure)
                await send(message)

            try:
                await app(scope, receive, bounded_send)
                if not ended:
                    raise AiException(failure)
                completed = True
            finally:
                request_id = scope.get("state", {}).get("request_id")

        async def invoke_once() -> bytes:
            # 异常响应可能没有完整 HTTP 帧，只有应用正常退出且收齐一份回执才可解析。
            async with httpx.ASGITransport(
                app=bounded_app, client=client, raise_app_exceptions=False
            ) as transport:
                response = await transport.handle_async_request(request)
                try:
                    if not matched:
                        raise ServiceException(Errors.CATALOG_CHANGED)
                    if not completed or request_id is None:
                        raise AiException(failure)
                    return await response.aread()
                finally:
                    await response.aclose()

        try:
            raw = await app.state.application_context.tasks.run_isolated(invoke_once)
            data = self._data(raw, request_id, detail.effect == "write", unknown_codes)
        except AiException:
            if detail.effect == "write":
                raise ServiceException(
                    Errors.RESULT_UNKNOWN, context={"target_request_id": request_id}
                ) from None
            raise

        try:
            values = FieldValues(self.dates, self.translator, FieldValues.language(self.translator))
            return ResultUtils.project(data, detail, fields, limit, request_id, values)
        except AiException as exc:
            if detail.effect != "write" or exc.error_code != AiErrorCodes.RESULT_TOO_LARGE:
                raise
            # 原接口成功已证实，投影装不下时仍须将提交事实和请求号交给确认服务。
            return ToolResult(
                data=None, omitted=(), truncated=True, returned=0, target_request_id=request_id
            )

    def _data(
        self,
        raw: bytes,
        request_id: str,
        writing: bool,
        unknown_codes: tuple[int, ...],
    ) -> JsonValue:
        try:
            result = Result[JsonValue].model_validate_json(raw, strict=True)
            if not {"code", "message", "data", "error"} <= result.model_fields_set:
                raise AiException(AiErrorCodes.TOOL_FAILED)
            if result.code != 0:
                code = self.codes.get_by_code(result.code)
                if code is None or result.code in unknown_codes or result.data is not None:
                    raise AiException(AiErrorCodes.TOOL_FAILED)
                if code in (
                    SecurityErrorCodes.MISSING,
                    SecurityErrorCodes.INVALID,
                    SecurityErrorCodes.EXPIRED,
                    SecurityErrorCodes.REVOKED,
                    SecurityErrorCodes.DISABLED,
                    SecurityErrorCodes.DENIED,
                    GlobalErrorCodeConstants.DEMO_DENY,
                ):
                    raise SecurityException(code)
                if writing and code in (
                    GlobalErrorCodeConstants.UNAUTHORIZED,
                    GlobalErrorCodeConstants.FORBIDDEN,
                ):
                    raise SecurityException(code)
                if code == GlobalErrorCodeConstants.VALIDATION_ERROR:
                    ArgumentUtils.invalid("arguments", "invalid_value")
                failure = ServiceException(code, context={"target_request_id": request_id})
                if writing:
                    # 只传递完整业务回执中的公开提示。诊断、异常原文和调试字段不进入确认记录。
                    # HTTP 外壳没有保留原异常类。框架依赖错误（包括提交后故障）不能证明业务失败。
                    source, _, _ = self.codes.get_all_detail()[result.code]
                    if (
                        failure.is_system_error
                        or source.startswith("framework.starter_")
                        or not result.message.strip()
                    ):
                        raise AiException(AiErrorCodes.TOOL_FAILED)
                    failure.context["public_message"] = result.message[:255]
                raise failure
            if result.error is not None:
                raise AiException(AiErrorCodes.TOOL_FAILED)
            return result.data
        except ValidationError:
            raise AiException(AiErrorCodes.TOOL_FAILED) from None

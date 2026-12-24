from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from loguru import logger
from starlette.exceptions import HTTPException

from framework.common.diagnostics.exception_trace_formatter import ExceptionTraceFormatter
from framework.common.diagnostics.safe_exception_diagnostics import SafeExceptionDiagnostics
from framework.common.exception.constants.global_error_code_constants import (
    GlobalErrorCodeConstants,
)
from framework.common.exception.core.error_code import ErrorCode
from framework.common.exception.core.exception_trace_reporter import ExceptionTraceReporter
from framework.common.exception.core.exception_translator import ExceptionTranslator
from framework.common.exception.exceptions.base_business_exception import (
    BaseBusinessException,
)
from framework.common.security.sanitizer import Sanitizer
from framework.starter_web.context.http_observation import HttpObservation
from framework.starter_web.exception.error_log_recorder import ErrorLogRecorder
from framework.starter_web.exception.exception_logger import ExceptionLogger
from framework.starter_web.exception.exception_response_builder import (
    ExceptionResponseBuilder,
    PublicPayloadEncodingError,
)
from framework.starter_web.exception.exception_util import ExceptionUtil
from framework.starter_web.exception.reported_http_failure import ReportedHttpFailure
from framework.starter_web.exception.validation_error_mapper import ValidationErrorMapper
from framework.starter_web.response.response_headers import ResponseHeaders
from framework.starter_web.routing.route_trace import RouteTrace


class GlobalExceptionHandler:
    """全局异常处理器。

    统一封装对 Starlette/FastAPI HTTPException、请求校验异常、业务异常以及系统未捕获异常的响应与记录逻辑。
    每个应用创建自己的实例，将记录器、翻译器、调试开关与追踪器在构造时传入。
    调用 register(app) 完成注册；缺省不记录到外部服务，也不输出调试详情。
    """

    def __init__(
        self,
        trace_reporter: ExceptionTraceReporter | None = None,
        *,
        translator: ExceptionTranslator | None = None,
        error_recorder: ErrorLogRecorder | None = None,
        debug: bool = False,
    ) -> None:
        """保存当前应用的异常处理依赖，不读写其他应用的配置。"""
        self.trace_reporter = trace_reporter
        self.translator = translator
        self.error_recorder = error_recorder
        self.debug = debug

    def register(self, app: FastAPI) -> None:
        """将当前处理器实例的各异常处理方法注册至 FastAPI 应用。"""
        app.add_exception_handler(HTTPException, self.handle_http_exception)
        app.add_exception_handler(RequestValidationError, self.handle_validation_exception)
        app.add_exception_handler(BaseBusinessException, self.handle_business_exception)
        app.add_exception_handler(Exception, self.handle_internal_server_error)

    async def handle_http_exception(self, request: Request, exc: HTTPException) -> Response:
        """处理 FastAPI/Starlette HTTPException 并返回统一响应。"""
        if exc.status_code == 204 or 300 <= exc.status_code < 400:
            return Response(status_code=exc.status_code, headers=exc.headers)
        self._record_to_span(exc)
        error_code = ExceptionUtil.get_error_code(exc)
        msg = self._translate_message(
            request, ExceptionUtil.get_message_key(exc), ExceptionUtil.get_error_msg(exc)
        )
        if exc.status_code >= status.HTTP_500_INTERNAL_SERVER_ERROR:
            logger.error(
                "HTTP 服务端异常：{}，code：{}，msg：{}，路径：{}",
                exc.status_code,
                error_code.code,
                msg,
                self._request_route_path(request),
            )
        else:
            logger.warning(
                "HTTP 客户端异常：{}，code：{}，msg：{}，路径：{}",
                exc.status_code,
                error_code.code,
                msg,
                self._request_route_path(request),
            )
        await self._record_error(request, exc, error_code, msg)
        return self._build_json_response(request, error_code, msg, exc, None, exc.headers)

    async def handle_validation_exception(
        self, request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """处理请求参数校验异常并返回统一响应。"""
        self._record_to_span(exc)
        error_code = GlobalErrorCodeConstants.VALIDATION_ERROR
        msg = self._translate_message(request, error_code.message_key, error_code.description)
        details = ValidationErrorMapper.map(
            exc.errors(),
            lambda key, default, args: self._translate_message(request, key, default, args=args),
        )
        logger.warning(
            "参数校验异常：{}，路径：{}，detail：{}",
            msg,
            self._request_route_path(request),
            details.fields,
        )
        await self._record_error(request, exc, error_code, msg)
        return self._build_json_response(request, error_code, msg, exc, details, None)

    async def handle_business_exception(
        self, request: Request, exc: BaseBusinessException
    ) -> JSONResponse:
        """处理业务异常并记录日志、错误表和统一响应。"""
        self._record_to_span(exc)
        error_code = exc.error_code
        msg = Sanitizer.sanitize_text(exc.msg)
        message_key = exc.message_key
        # 显式提示或格式失败后的默认提示，不能再被错误码的通用翻译覆盖。
        if exc._message_translation_enabled and not exc._message_format_failed:
            msg = self._translate_message(request, message_key, msg, args=exc.format_args)
        ExceptionLogger.log(exc, error_code, msg, self._request_route_path(request))
        await self._record_error(request, exc, error_code, msg)
        headers = None
        if exc.retryable and exc.retry_after is not None:
            headers = {"Retry-After": str(exc.retry_after)}
        return self._build_json_response(request, error_code, msg, exc, None, headers)

    async def handle_internal_server_error(self, request: Request, exc: Exception) -> Response:
        """处理未捕获异常并返回内部错误统一响应。"""
        if isinstance(exc, ReportedHttpFailure):
            # 原生 ServerErrorMiddleware 在已发头时仍调用本入口，但不会发送此响应。
            return Response(status_code=500)
        error_code, msg = await self.record_internal_error(request, exc)
        return self._build_json_response(request, error_code, msg, exc, None, None)

    async def record_internal_error(
        self, request: Request, exc: Exception
    ) -> tuple[ErrorCode, str]:
        """记录原始故障的安全投影；已开始发送的响应只调用此入口，不再构造错误正文。"""
        self._record_to_span(exc)
        error_code = GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR
        msg = self._translate_message(request, error_code.message_key, error_code.description)
        ExceptionLogger.log(exc, error_code, msg, self._request_route_path(request))
        await self._record_error(request, exc, error_code, msg)
        observation = HttpObservation.find(request.scope)
        if observation is not None:
            observation.failure_recorded = True
        return error_code, msg

    def _response_headers(self, headers: Mapping[str, str] | None = None) -> dict[str, str]:
        """声明响应随请求语言变化，并保留认证、重试和已有 Vary 约定。"""
        result = ResponseHeaders.with_language(headers, translated=self.translator is not None)
        result["cache-control"] = "no-store"
        return result

    def _record_to_span(self, exc: Exception) -> None:
        """将异常记录到链路追踪适配器。"""
        if self.trace_reporter is None:
            return
        try:
            self.trace_reporter.on_error(SafeExceptionDiagnostics.snapshot(exc))
        except Exception as e:
            logger.warning("异常链路追踪记录失败：{}", "".join(ExceptionTraceFormatter.format(e)))

    def _translate_message(
        self,
        request: Request,
        message_key: str | None,
        default: str | None = None,
        args: Sequence[Any] | None = None,
    ) -> str:
        """按请求上下文翻译异常消息，失败时返回兜底文案。"""
        if not message_key or self.translator is None:
            return Sanitizer.sanitize_text(default or message_key or "")
        try:
            return Sanitizer.sanitize_text(
                self.translator.translate_any_scope(
                    message_key,
                    request.headers.get("Accept-Language"),
                    default=default,
                    args=args,
                )
            )
        except Exception as e:
            logger.warning(
                "异常文案翻译失败：{}，{}",
                Sanitizer.sanitize_text(message_key),
                "".join(ExceptionTraceFormatter.format(e)),
            )
            return Sanitizer.sanitize_text(default or message_key)

    async def _record_error(
        self,
        request: Request,
        exc: Exception,
        error_code: ErrorCode,
        msg: str,
    ) -> None:
        """由当前应用的记录器统一处理需要持久化的诊断事件。"""
        observation = HttpObservation.find(request.scope)
        if observation is not None:
            observation.business_code = error_code.code
        if self.error_recorder is not None and self._should_record_error(exc):
            await self.error_recorder.record(request, exc, error_code, msg)

    @staticmethod
    def _should_record_error(exc: Exception) -> bool:
        """业务异常采用自身诊断策略；原生 HTTP 与未捕获故障在协议边界分类。"""
        if isinstance(exc, BaseBusinessException):
            return exc.record_error
        if isinstance(exc, HTTPException):
            return 500 <= exc.status_code < 600
        return not isinstance(exc, RequestValidationError)

    def _build_json_response(
        self,
        request: Request,
        error_code: ErrorCode,
        msg: str,
        exc: Exception,
        error: Any,
        headers: Mapping[str, str] | None,
    ) -> JSONResponse:
        """编码异常响应；遇到不可公开编码对象时报告故障并返回受控系统错误。"""
        try:
            content = ExceptionResponseBuilder.build(
                error_code,
                msg,
                exc=exc,
                error=error,
                translate=lambda key, default, args: self._translate_message(
                    request, key, default, args=args
                ),
                debug=self.debug,
            )
        except PublicPayloadEncodingError as encoding_error:
            logger.error("异常响应序列化失败：{}", encoding_error)
            fallback_code = GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR
            observation = HttpObservation.find(request.scope)
            if observation is not None:
                observation.business_code = fallback_code.code
            fallback_msg = self._translate_message(
                request, fallback_code.message_key, fallback_code.description
            )
            return JSONResponse(
                status_code=200,
                content=ExceptionResponseBuilder.build_internal_error_content(fallback_msg),
                headers=self._response_headers(),
            )
        return JSONResponse(
            status_code=200,
            content=content,
            headers=self._response_headers(headers),
        )

    @staticmethod
    def _request_route_path(request: Request) -> str:
        """仅记录低基数路由模板，避免 URL capability 进入异常日志。"""
        return RouteTrace.resolve_template(request.scope)

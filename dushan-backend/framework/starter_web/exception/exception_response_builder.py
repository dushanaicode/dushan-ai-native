import math
from collections.abc import Callable, Mapping
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel

from framework.common.diagnostics.exception_trace_formatter import ExceptionTraceFormatter
from framework.common.diagnostics.safe_exception_diagnostics import SafeExceptionDiagnostics
from framework.common.exception.constants.global_error_code_constants import (
    GlobalErrorCodeConstants,
)
from framework.common.exception.core.error_code import ErrorCode
from framework.common.exception.core.error_details import ErrorDetails
from framework.common.exception.exceptions.base_business_exception import (
    BaseBusinessException,
)
from framework.common.security.sanitizer import Sanitizer


class PublicPayloadEncodingError(TypeError):
    """异常响应扩展数据包含不可公开编码对象或循环引用时抛出。"""


class ExceptionResponseBuilder:
    """构建code/message/data/error异常响应，公开详情与内部诊断分开处理。

    使用 build 生成可编码字典，HTTP 状态由上层异常处理器单独决定。
    仅当本次调用显式传入 debug=True 时包含脱敏上下文和堆栈。
    构建器无可变全局状态，不同应用分别传入自己的配置。
    """

    @classmethod
    def _encode_public_key(cls, key: Any) -> str:
        """仅允许受控标量作为公开映射键，不调用任意对象的字符串表示。"""
        if isinstance(key, Enum):
            key = key.value
        if type(key) in (str, int, bool):
            return str(key)
        if type(key) is float:
            if not math.isfinite(key):
                raise PublicPayloadEncodingError("异常响应映射键包含非有限浮点数")
            return str(key)
        raise PublicPayloadEncodingError(f"异常响应不支持非公开映射键类型：{type(key).__name__}")

    @classmethod
    def _encode_public_value(cls, value: Any, seen: set[int]) -> Any:
        """严格校验并编码公开数据结构，拒绝任意对象回退为字符串或展开内部属性。"""
        if value is None:
            return None
        if isinstance(value, Enum):
            object_id = id(value)
            if object_id in seen:
                raise PublicPayloadEncodingError("异常响应包含循环引用枚举")
            seen.add(object_id)
            try:
                return cls._encode_public_value(value.value, seen)
            finally:
                seen.remove(object_id)
        if type(value) in (bool, int, str):
            return value
        if type(value) is float:
            if not math.isfinite(value):
                raise PublicPayloadEncodingError("异常响应包含非有限浮点数")
            return value
        if isinstance(value, Decimal):
            if not value.is_finite():
                raise PublicPayloadEncodingError("异常响应包含非有限小数")
            encoded = jsonable_encoder(value)
            if type(encoded) is float and not math.isfinite(encoded):
                raise PublicPayloadEncodingError("异常响应包含超出 JSON 范围的小数")
            return encoded
        if isinstance(value, (datetime, date, time, UUID)):
            return jsonable_encoder(value)
        if isinstance(value, BaseModel):
            object_id = id(value)
            if object_id in seen:
                raise PublicPayloadEncodingError("异常响应包含循环引用模型")
            seen.add(object_id)
            try:
                try:
                    dumped = value.model_dump(by_alias=True)
                except (TypeError, ValueError):
                    raise PublicPayloadEncodingError(
                        f"异常响应模型编码失败：{type(value).__name__}"
                    ) from None
                return cls._encode_public_value(dumped, seen)
            finally:
                seen.remove(object_id)
        if isinstance(value, Mapping):
            object_id = id(value)
            if object_id in seen:
                raise PublicPayloadEncodingError("异常响应包含循环引用映射")
            seen.add(object_id)
            try:
                return {
                    cls._encode_public_key(k): cls._encode_public_value(v, seen)
                    for k, v in value.items()
                }
            finally:
                seen.remove(object_id)
        if isinstance(value, (list, tuple, set, frozenset)):
            object_id = id(value)
            if object_id in seen:
                raise PublicPayloadEncodingError("异常响应包含循环引用序列")
            seen.add(object_id)
            try:
                return [cls._encode_public_value(item, seen) for item in value]
            finally:
                seen.remove(object_id)
        raise PublicPayloadEncodingError(f"异常响应不支持非公开对象类型：{type(value).__name__}")

    @staticmethod
    def build_internal_error_content(message: str) -> dict[str, Any]:
        """生成不含扩展载荷与内部诊断的固定受控错误响应。"""
        return {
            "code": GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR.code,
            "message": Sanitizer.sanitize_text(message),
            "data": None,
            "error": None,
        }

    @staticmethod
    def build(
        error_code: ErrorCode,
        message: str,
        data: Any = None,
        exc: Exception | None = None,
        *,
        error: ErrorDetails | None = None,
        translate: Callable[[str, str, tuple[str, ...]], str] | None = None,
        debug: bool = False,
    ) -> dict[str, Any]:
        """构建脱敏的错误响应，并按异常声明保留重试信息。"""
        if exc is not None:
            exc = SafeExceptionDiagnostics.snapshot(exc)
        # 先按公开结构严格编码再脱敏，拒绝非公开对象与敏感文本绕过清理。
        safe_data = Sanitizer.sanitize_sensitive_data(
            ExceptionResponseBuilder._encode_public_value(data, set())
        )
        details = (
            {}
            if error is None
            else error.model_dump(
                by_alias=True, exclude_none=True, exclude_defaults=True, exclude={"debug"}
            )
        )
        response: dict[str, Any] = {
            "code": error_code.code,
            "message": Sanitizer.sanitize_text(message),
            "data": safe_data,
            "error": None,
        }

        if isinstance(exc, BaseBusinessException) and exc.field_errors:
            fields = []
            for item in exc.field_errors:
                field = item.model_dump()
                if item.message_key is not None and translate is not None:
                    field["message"] = translate(item.message_key, item.message, item.format_args)
                fields.append(field)
            details["fields"] = fields

        # 业务异常可显式告诉调用方是否适合重试。
        if isinstance(exc, BaseBusinessException) and exc.retryable:
            details["retryable"] = True
            if exc.retry_after is not None:
                details["retryAfter"] = exc.retry_after

        # 仅调试模式包含上下文与堆栈，生产响应不暴露内部诊断信息。
        if debug and exc is not None:
            debug_info: dict[str, Any] = {
                "exception_type": type(exc).__name__,
            }
            if isinstance(exc, BaseBusinessException):
                if exc.context:
                    debug_info["context"] = exc.context
                if exc.__cause__:
                    cause_message = Sanitizer.sanitize_log_value(exc.__cause__)
                    debug_info["cause"] = f"{type(exc.__cause__).__name__}: {cause_message}"
            debug_info["stacktrace"] = ExceptionTraceFormatter.format(exc)
            details["debug"] = Sanitizer.sanitize_sensitive_data(
                ExceptionResponseBuilder._encode_public_value(debug_info, set())
            )

        if details:
            response["error"] = Sanitizer.sanitize_sensitive_data(
                ExceptionResponseBuilder._encode_public_value(details, set())
            )
        return response

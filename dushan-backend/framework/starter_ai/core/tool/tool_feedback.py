import json
import re
from collections.abc import Sequence

from pydantic import ValidationError

from framework.common.exception.constants.global_error_code_constants import (
    GlobalErrorCodeConstants,
)
from framework.common.exception.core.error_code import ErrorCode
from framework.common.exception.exceptions.base_business_exception import BaseBusinessException
from framework.common.security.sanitizer import Sanitizer
from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes
from framework.starter_ai.model.model_message import ModelMessage
from framework.starter_ai.model.tool_call import ToolCall
from framework.starter_i18n.public import AcceptLanguageParser, I18nTranslator
from framework.starter_web.public import RequestContext, ValidationErrorMapper


class ToolFeedback:
    """只给模型发送受控原因。失败调用的历史也不携带原参数。"""

    _path = re.compile(r"[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*|\[\d+\])*", re.ASCII)

    def __init__(self, call_id: str, name: str, translator: I18nTranslator) -> None:
        self._id = call_id
        self._name = name
        self._translator = translator
        self._locale = AcceptLanguageParser(translator.catalog.options).detect_lang(
            RequestContext.current().accept_language
        )

    def reject(self, code: ErrorCode, reason: str) -> tuple[ModelMessage, ModelMessage]:
        content = json.dumps(
            {"code": code.code, "reason": Sanitizer.sanitize_text(reason)},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        redacted = ToolCall(call_id=self._id, name=self._name, arguments={})
        return (
            ModelMessage(role="assistant", content=None, call=redacted, tool_call_id=None),
            ModelMessage(role="tool", content=content, call=None, tool_call_id=self._id),
        )

    def invalid(self, reason: str) -> tuple[ModelMessage, ModelMessage]:
        return self.reject(AiErrorCodes.INVALID_TOOL_CALL, reason)

    def _translated(self, key: str, args: Sequence[object] | None) -> str | None:
        # 未登记的键既不能按原文回显，也不能按 i18n 缺失策略把键名发给模型。
        if self._translator.catalog.resolve(key, self._locale) is None:
            return None
        return self._translator.translate_any_scope(key, self._locale, args=args, default="")

    def proposal_rejected(self, error: BaseBusinessException) -> tuple[ModelMessage, ModelMessage]:
        code = error.error_code
        text = self._translator.translate_any_scope(
            code.message_key, self._locale, args=error.format_args
        )
        return self.reject(code, text)

    def _field(self, path: str, message: str | None) -> str:
        if len(path) > 128 or not self._path.fullmatch(path):
            path = "arguments"
        if not message:
            if self._locale == "en-US":
                return f"Check {path} against the tool definition (invalid_value)."
            return f"请按工具定义修正字段 {path}（invalid_value）。"
        return f"{path}: {message}" if self._locale == "en-US" else f"{path}：{message}"

    def validation(self, error: ValidationError) -> tuple[ModelMessage, ModelMessage]:
        errors = error.errors(include_input=False, include_url=False)[:5]
        for detail in errors:
            # 多余字段名和 ValueError 的文本来自输入，不能将它们交给模型。
            if detail["type"] == "extra_forbidden":
                detail["loc"] = detail["loc"][:-1]
            elif detail["type"] == "value_error":
                detail["type"] = "invalid_value"

        def translate(key, _default, args):
            message = self._translated(key, args)
            if not message:
                return self._translator.translate_any_scope(
                    "validation.invalid_value", self._locale
                )
            return message

        mapped = ValidationErrorMapper.map(errors, translate)
        return self.invalid("\n".join(self._field(f.field, f.message) for f in mapped.fields))

    def too_large(self) -> tuple[ModelMessage, ModelMessage]:
        return self.reject(
            AiErrorCodes.RESULT_TOO_LARGE, "结果过大，请缩小查询范围或减少每页条数。"
        )

    def business(self, error: BaseBusinessException) -> tuple[ModelMessage, ModelMessage]:
        code = error.error_code
        if error.is_system_error:
            raise error
        if code == AiErrorCodes.RESULT_TOO_LARGE:
            return self.too_large()
        # SPI 也可能直接抛出封装引擎码的业务异常。按受控错误定义区分，不读异常原文。
        if (
            code.message_key.startswith("starter_ai.error.")
            and code != AiErrorCodes.INVALID_TOOL_CALL
        ) or code.message_key in {
            "ai.error.ai_disabled",
            "ai.error.config_invalid",
            "ai.error.session_changed",
        }:
            raise error
        if (
            code in (GlobalErrorCodeConstants.FORBIDDEN, GlobalErrorCodeConstants.UNAUTHORIZED)
            or code.message_key == "security.denied"
        ):
            return self.reject(code, "当前无权执行该操作，请告知员工。")
        if error.field_errors:
            reasons = []
            for field in error.field_errors[:5]:
                key = field.message_key
                if key == "validation.local_time":
                    message = (
                        "Enter a valid local date and time including seconds. Specify the UTC offset during daylight saving transitions."
                        if self._locale == "en-US"
                        else "请填写有效的本地日期和时间，写到秒。夏令时切换时请给出明确的 UTC 偏移。"
                    )
                else:
                    message = self._translated(key, field.format_args) if key is not None else None
                reasons.append(self._field(field.field, message))
            return self.invalid("\n".join(reasons))
        if code == AiErrorCodes.INVALID_TOOL_CALL:
            return self.invalid(self._field("arguments", None))
        message = self._translated(error.message_key, error.format_args)
        if message:
            return self.reject(code, message)
        if code in (
            GlobalErrorCodeConstants.VALIDATION_ERROR,
            GlobalErrorCodeConstants.BAD_REQUEST,
        ):
            return self.invalid(self._field("arguments", None))
        return self.reject(
            code,
            "A business rule prevented this action. Adjust the request or let the employee know."
            if self._locale == "en-US"
            else "业务规则拒绝了本次操作，请调整条件或告知员工。",
        )

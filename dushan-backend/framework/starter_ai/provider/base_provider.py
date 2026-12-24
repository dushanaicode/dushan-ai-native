import json
import math
import re
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Mapping
from typing import ClassVar

from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes
from framework.starter_ai.exception.ai_exception import AiException
from framework.starter_ai.model.model_request import ModelChunk, ModelRequest
from framework.starter_ai.model.model_target import ModelTarget
from framework.starter_ai.model.tool_delta_chunk import ToolDeltaChunk


class BaseProvider(ABC):
    """每次 stream 独立持有解析状态。结束帧只能在确认协议完整后产出。"""

    protocol: ClassVar[str]

    @abstractmethod
    def stream(self, target: ModelTarget, request: ModelRequest) -> AsyncIterator[ModelChunk]: ...

    def input_bytes(self, target: ModelTarget, request: ModelRequest) -> int:
        """使用不同线格式的协议须按实际出站体计数。"""
        return len(request.model_dump_json().encode())

    @staticmethod
    def provider_for(code: str, providers: Mapping[str, "BaseProvider"]) -> "BaseProvider":
        if code not in providers:
            raise AiException(AiErrorCodes.PROTOCOL_UNAVAILABLE)
        return providers[code]

    @staticmethod
    def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError("重复键")
        return values

    @staticmethod
    def _finite(value: str) -> float:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("非有限数值")
        return number

    @classmethod
    def decode_object(cls, value: str) -> dict:
        data = json.loads(
            value,
            object_pairs_hook=cls._unique,
            parse_float=cls._finite,
            parse_constant=cls._finite,
        )
        if not isinstance(data, dict):
            raise ValueError("需要 JSON 对象")
        # json.loads 接受孤立代理项。转义还原后须能无损编码，避免送入工具或历史时静默改值。
        if "\\u" in value:
            json.dumps(data, ensure_ascii=False).encode()
        return data

    @staticmethod
    def assemble_tool_call(parts: list[ToolDeltaChunk]) -> tuple[str, str, str]:
        """先验证调用标识与传输边界。完整参数的内容错误由循环反馈给模型。"""
        call_id = "".join(p.call_id for p in parts if p.call_id is not None)
        name = "".join(p.name for p in parts if p.name is not None)
        args = "".join(p.arguments_delta for p in parts if p.arguments_delta is not None)
        if (
            not call_id
            or not call_id.isprintable()
            or not call_id.strip()
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name)
            or len(args.encode()) > 16384
        ):
            raise AiException(AiErrorCodes.INVALID_TOOL_CALL)
        return call_id, name, args


provider_for = BaseProvider.provider_for

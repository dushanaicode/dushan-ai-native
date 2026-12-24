from collections.abc import Iterator

from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes
from framework.starter_ai.exception.ai_exception import AiException
from framework.starter_ai.model.finish_chunk import FinishChunk
from framework.starter_ai.model.model_request import ModelChunk
from framework.starter_ai.model.text_chunk import TextChunk
from framework.starter_ai.model.tool_delta_chunk import ToolDeltaChunk
from framework.starter_ai.model.usage_chunk import UsageChunk
from framework.starter_ai.provider.base_provider import BaseProvider


class ChatCompletionsParser:
    """按字节收帧，只有协议结束且传输完整才发出 finish。"""

    def __init__(self) -> None:
        self._line = bytearray()
        self._data: list[str] = []
        self._frame_size = 0
        self._text_size = 0
        self._argument_size = 0
        self._has_id = False
        self._has_name = False
        self._has_tool = False
        self._usage = False
        self._reason: str | None = None
        self._done = False

    def feed(self, chunk: bytes) -> Iterator[ModelChunk]:
        try:
            offset = 0
            while offset < len(chunk):
                end = chunk.find(b"\n", offset)
                stop = len(chunk) if end < 0 else end + 1
                self._frame_size += stop - offset
                if self._frame_size > 65536:
                    raise AiException(AiErrorCodes.INVALID_STREAM)
                self._line.extend(chunk[offset:stop])
                if end < 0:
                    return
                offset = stop
                line = self._line[:-1].decode("utf-8").removesuffix("\r")
                self._line.clear()
                if "\r" in line:
                    raise AiException(AiErrorCodes.INVALID_STREAM)
                if not line:
                    self._frame_size = 0
                    if self._data:
                        value = "\n".join(self._data)
                        self._data.clear()
                        yield from self._frame(value)
                elif line.startswith("data:"):
                    self._data.append(line[5:].removeprefix(" "))
                elif not line.startswith(":"):
                    raise AiException(AiErrorCodes.INVALID_STREAM)
        except (ValueError, RecursionError, KeyError, TypeError):
            raise AiException(AiErrorCodes.INVALID_STREAM) from None

    def _frame(self, value: str) -> Iterator[ModelChunk]:
        if self._done:
            raise AiException(AiErrorCodes.INVALID_STREAM)
        if value == "[DONE]":
            if self._reason is None:
                raise AiException(AiErrorCodes.INVALID_STREAM)
            self._done = True
            return
        frame = BaseProvider.decode_object(value)
        if "error" in frame:
            raise AiException(AiErrorCodes.UPSTREAM_FAILED)
        choices = frame["choices"]
        if not isinstance(choices, list) or len(choices) > 1:
            raise AiException(AiErrorCodes.INVALID_STREAM)
        if choices:
            choice = choices[0]
            if self._reason is not None or type(choice["index"]) is not int or choice["index"] != 0:
                raise AiException(AiErrorCodes.INVALID_STREAM)
            delta = choice["delta"]
            if not isinstance(delta, dict) or delta.get("role") not in {None, "assistant"}:
                raise AiException(AiErrorCodes.INVALID_STREAM)
            if any(delta.get(k) is not None for k in ("refusal", "function_call", "audio")):
                raise AiException(AiErrorCodes.INVALID_STREAM)
            # role 空帧与厂商的推理等附加字段不进入可见正文。
            content = delta.get("content")
            if content is not None and content != "":
                text = TextChunk(kind="text", text=content)
                self._text_size += len(text.text.encode())
                if self._text_size > 65536:
                    raise AiException(AiErrorCodes.INVALID_STREAM)
                yield text
            calls = delta.get("tool_calls")
            if calls is not None:
                if not isinstance(calls, list):
                    raise AiException(AiErrorCodes.INVALID_STREAM)
                # 不同调用的增量可以交错。只合并索引 0，不能把后一条的参数拼到第一条上。
                seen_first = False
                for item in calls:
                    index = item["index"]
                    if type(index) is not int or index < 0 or (index == 0 and seen_first):
                        raise AiException(AiErrorCodes.INVALID_STREAM)
                    self._has_tool = True
                    if index == 0:
                        seen_first = True
                        yield self._tool_delta(item)
            reason = choice.get("finish_reason")
            if reason is not None:
                if reason == "length":
                    # 先交付同帧的实测用量，再拒绝被截断的回答或调用。
                    self._reason = reason
                elif reason == "stop" and self._text_size and not self._has_tool:
                    self._reason = reason
                elif (
                    reason == "tool_calls"
                    and self._has_tool
                    and self._has_name
                    and self._has_id
                    and self._argument_size
                ):
                    self._reason = reason
                else:
                    raise AiException(AiErrorCodes.INVALID_STREAM)
        usage = frame.get("usage")
        if usage is not None:
            if self._usage or self._reason is None:
                raise AiException(AiErrorCodes.INVALID_STREAM)
            self._usage = True
            yield UsageChunk(
                kind="usage",
                input_tokens=usage["prompt_tokens"],
                output_tokens=usage["completion_tokens"],
            )
        if self._reason == "length":
            raise AiException(AiErrorCodes.INVALID_STREAM)

    def _tool_delta(self, item: dict) -> ToolDeltaChunk:
        if item.get("type") not in {None, "function"}:
            raise AiException(AiErrorCodes.INVALID_STREAM)
        function = item["function"]
        if not isinstance(function, dict):
            raise AiException(AiErrorCodes.INVALID_STREAM)
        part = ToolDeltaChunk(
            kind="tool_delta",
            index=0,
            call_id=item.get("id"),
            name=function.get("name"),
            arguments_delta=function.get("arguments"),
        )
        if part.call_id:
            # ID 可分片且片段可重复。完整标识在组装后校验。
            self._has_id = True
        if part.name:
            if self._argument_size:
                raise AiException(AiErrorCodes.INVALID_STREAM)
            self._has_name = True
        if part.arguments_delta is not None:
            self._argument_size += len(part.arguments_delta.encode())
            if self._argument_size > 16384:
                raise AiException(AiErrorCodes.INVALID_TOOL_CALL)
        return part

    def finish(self) -> FinishChunk:
        if not self._done or self._line or self._data:
            raise AiException(AiErrorCodes.INVALID_STREAM)
        return FinishChunk(kind="finish", reason=self._reason)

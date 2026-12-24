import json
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import override

import httpx

from framework.starter_ai.core.model_client import ModelClient
from framework.starter_ai.decorators.ai_provider import ai_provider
from framework.starter_ai.model.model_message import ModelMessage
from framework.starter_ai.model.model_request import ModelChunk, ModelRequest
from framework.starter_ai.model.model_target import ModelTarget
from framework.starter_ai.provider.base_provider import BaseProvider
from framework.starter_ai.provider.chat_completions_parser import ChatCompletionsParser


@ai_provider("chat_completions")
class ChatCompletionsProvider(BaseProvider):
    def __init__(self, client: ModelClient) -> None:
        self._client = client

    @staticmethod
    def _message(message: ModelMessage) -> dict:
        data = {"role": message.role, "content": message.content}
        if message.tool_call_id is not None:
            data["tool_call_id"] = message.tool_call_id
        call = message.call
        if call is not None:
            data["tool_calls"] = [
                {
                    "id": call.call_id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(
                            call.arguments,
                            ensure_ascii=False,
                            separators=(",", ":"),
                            allow_nan=False,
                        ),
                    },
                }
            ]
        return data

    def build_request(self, target: ModelTarget, request: ModelRequest) -> httpx.Request:
        body = {
            "model": target.remote_name,
            "messages": [self._message(item) for item in request.messages],
            "max_tokens": request.max_tokens,
            "stream": True,
            "n": 1,
            "stream_options": {"include_usage": True},
        }
        if request.tool_choice is not None:
            body["tool_choice"] = request.tool_choice
        if request.tools:
            body["parallel_tool_calls"] = False
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.input_schema,
                    },
                }
                for tool in request.tools
            ]
        return httpx.Request(
            "POST",
            target.base_url.rstrip("/") + "/chat/completions",
            headers={"Accept": "text/event-stream"},
            json=body,
        )

    @override
    def input_bytes(self, target: ModelTarget, request: ModelRequest) -> int:
        return len(self.build_request(target, request).content)

    @override
    async def stream(
        self, target: ModelTarget, request: ModelRequest
    ) -> AsyncGenerator[ModelChunk, None]:
        parser = ChatCompletionsParser()
        async with aclosing(
            self._client.stream(target, self.build_request(target, request))
        ) as chunks:
            async for chunk in chunks:
                for item in parser.feed(chunk):
                    yield item
        yield parser.finish()

import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack
from typing import override

from anyio import CancelScope, create_task_group
from fastapi.sse import format_sse_event
from loguru import logger
from pydantic.alias_generators import to_camel
from starlette.types import Message, Receive, Scope, Send

from framework.common.exception import BaseBusinessException
from framework.common.utils import AsyncioUtils
from framework.starter_ai.public import (
    AiErrorCodes,
    AiEvent,
    AiException,
    Error,
    Proposal,
    Search,
    Start,
    ToolCallingEngine,
    Turn,
)
from framework.starter_web.response.stream_integrity import StreamIntegrity
from framework.starter_web.response.streaming_result import StreamingResult
from module_ai.framework.chat.error_text import ErrorText
from module_ai.service.chat.chat_service import ChatService


class ChatStream(StreamingResult):
    """只供正文已消费的对话请求使用。发送者始终留在请求的身份和数据库作用域。"""

    media_type = "text/event-stream"
    _terminal = {"waiting", "done", "error", "cancelled"}

    def __init__(
        self, turn: Turn, engine: ToolCallingEngine, chat: ChatService, errors: ErrorText
    ) -> None:
        self.turn = turn
        self.chat = chat
        self.errors = errors
        self.events = engine.stream(turn)
        self.settled = False
        super().__init__(
            self._frames(),
            media_type=self.media_type,
            headers={"Cache-Control": "no-cache, no-store", "X-Accel-Buffering": "no"},
            integrity=StreamIntegrity(protocol="ai-chat-v1"),
        )

    @staticmethod
    def _encode(event: AiEvent, errors: ErrorText) -> bytes:
        data = event.data
        payload = {
            to_camel(key): value
            for key, value in data.model_dump(mode="json", by_alias=True).items()
        }
        if isinstance(data, Start):
            payload.update(conversationId=str(data.conversation_id), messageId=str(data.message_id))
        elif isinstance(data, Error):
            payload["errorText"] = errors.resolve(data.code)
        elif isinstance(data, Search):
            payload["matches"] = [
                {"routeKey": item.route_key, "summary": item.summary, "effect": item.effect}
                for item in data.matches
            ]
        elif isinstance(data, Proposal):
            payload.update(id=str(data.id), expiresAt=data.expires_at.isoformat(timespec="seconds"))
        frame = {
            "v": event.v,
            "seq": event.seq,
            "requestId": event.request_id,
            "type": event.type,
            "data": payload,
        }
        return format_sse_event(
            data_str=json.dumps(frame, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
            event=event.type,
            id=str(event.seq),
        )

    async def _settle(self, event: AiEvent, answer: str | None) -> None:
        if event.type != "waiting":
            code = event.data.code if isinstance(event.data, Error) else None
            await self.chat.finish(
                self.turn, event.data.state, answer if event.type == "done" else None, code
            )
        # waiting 已随提案在同一事务提交。末帧发送失败不能撤销已落账的结果。
        self.settled = True

    async def _frames(self) -> AsyncGenerator[bytes, None]:
        seq = 1
        parts = []
        answer = None
        step = AsyncExitStack()
        try:
            async for event in self.events:
                if (
                    event.request_id != self.turn.request_id
                    or event.seq != seq
                    or (event.type == "start") != (seq == 1)
                ):
                    raise AiException(AiErrorCodes.INVALID_STREAM)
                if event.type == "delta":
                    parts.append(event.data.text)
                elif event.type == "usage":
                    # 每次模型调用独立结算。工具轮的文字只能临时展示。
                    answer = "".join(parts)
                    parts.clear()
                if event.type in self._terminal:
                    if await anext(self.events, None) is not None:
                        raise AiException(AiErrorCodes.INVALID_STREAM)
                    if event.type == "done" and (not answer or parts):
                        raise AiException(AiErrorCodes.INVALID_STREAM)
                    if isinstance(event.data, Error):
                        logger.warning(
                            "ai.chat request_id={} code={}", self.turn.request_id, event.data.code
                        )
                    await self._settle(event, answer)
                    yield self._encode(event, self.errors)
                    return
                yield self._encode(event, self.errors)
                seq += 1
                if event.type == "usage":
                    await step.aclose()
                    await step.enter_async_context(self.chat.step_scope())
            raise AiException(AiErrorCodes.INVALID_STREAM)
        except BaseBusinessException as exc:
            phase = f" phase={exc.context['phase']}" if "phase" in exc.context else ""
            logger.warning(
                "ai.chat request_id={} code={} exception={}{}",
                self.turn.request_id,
                exc.error_code.code,
                type(exc).__name__,
                phase,
            )
            error = AiEvent(
                v=1,
                seq=seq,
                request_id=self.turn.request_id,
                type="error",
                data=Error(code=exc.error_code.code, state="failed"),
            )
            await self._settle(error, None)
            yield self._encode(error, self.errors)
        finally:
            with CancelScope(shield=True):
                async with asyncio.timeout(3):
                    try:
                        await self.events.aclose()
                    finally:
                        await step.aclose()

    async def _listen(self, receive: Receive, cancel: CancelScope) -> None:
        await self.listen_for_disconnect(receive)
        cancel.cancel()

    async def _cancel(self, timed_out: bool) -> None:
        async with asyncio.timeout(3):
            if timed_out:
                await self.chat.finish(self.turn, "failed", None, AiErrorCodes.TIMEOUT.code)
            else:
                await self.chat.finish(self.turn, "cancelled", None, None)

    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.turn.limits.turn_seconds
        timed_out = False

        async def send_frame(message: Message) -> None:
            nonlocal timed_out
            # 响应头、每次 yield 和最后的空包共享截止时间，清理与已提交的提案不受发送取消影响。
            try:
                if loop.time() >= deadline:
                    raise TimeoutError
                async with asyncio.timeout_at(deadline):
                    await send(message)
            except TimeoutError:
                timed_out = True
                raise

        try:
            async with create_task_group() as group:
                group.start_soon(self._listen, receive, group.cancel_scope)
                try:
                    await self.stream_response(send_frame)
                finally:
                    group.cancel_scope.cancel()
        except BaseExceptionGroup as errors:
            if len(errors.exceptions) == 1:
                raise errors.exceptions[0] from None
            raise
        finally:
            # 发送响应头失败时，未启动的异步生成器不会执行自己的 finally。
            if not self.settled:
                # 取消上下文中的数据库事务会把原取消识别成提交后故障。
                await AsyncioUtils.run_cancellation_shielded(self._cancel(timed_out))

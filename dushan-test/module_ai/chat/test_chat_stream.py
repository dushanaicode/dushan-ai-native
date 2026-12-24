import asyncio
import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from loguru import logger

from framework.common.exception import BaseBusinessException
from framework.starter_ai.public import (
    AiErrorCodes,
    AiEvent,
    Delta,
    Done,
    Error,
    Start,
    ToolEnd,
    ToolStart,
    UsageEvent,
)
from module_ai.framework.chat.chat_stream import ChatStream


@pytest.mark.parametrize("phase", [None, "tool_call"])
async def test_business_failure_logs_only_diagnostics(phase, error_texts):
    turn = SimpleNamespace(request_id="b" * 32, text="private-question")
    context = {"arguments": "private-arguments"}
    if phase is not None:
        context["phase"] = phase

    async def stream(req):
        yield AiEvent(
            v=1,
            seq=1,
            request_id=req.request_id,
            type="start",
            data=Start(conversation_id=123, message_id=124),
        )
        yield AiEvent(
            v=1, seq=2, request_id=req.request_id, type="delta", data=Delta(text="private-answer")
        )
        raise BaseBusinessException(AiErrorCodes.TOOL_FAILED, msg="private-body", context=context)

    chat = SimpleNamespace(finish=AsyncMock())
    response = ChatStream(turn, SimpleNamespace(stream=stream), chat, error_texts)
    records = []
    sink = logger.add(records.append, filter=ChatStream.__module__, level="WARNING")
    try:
        frames = [decode(frame) async for frame in response._frames()]
    finally:
        logger.remove(sink)
    assert frames[-1]["type"] == "error"
    (warning,) = records
    assert warning.record["level"].name == "WARNING"
    assert turn.request_id in warning and str(AiErrorCodes.TOOL_FAILED.code) in warning
    assert "BaseBusinessException" in warning
    if phase is None:
        assert "phase" not in warning
    else:
        assert f"phase={phase}" in warning
    assert "private-" not in warning and warning.record["exception"] is None


def decode(body):
    lines = body.decode().rstrip().splitlines()
    fields = dict(line.split(": ", 1) for line in lines)
    payload = json.loads(fields["data"])
    assert fields["id"] == str(payload["seq"])
    assert fields["event"] == payload["type"]
    assert payload["requestId"] == "b" * 32
    return payload


@pytest.mark.parametrize(
    "point", ["before", "first", "waiting", "tool", "final", "normal", "failed", "eof", "double"]
)
async def test_stream_lifetime(point, error_texts):
    before = asyncio.all_tasks()
    turn = SimpleNamespace(request_id="b" * 32, limits=SimpleNamespace(turn_seconds=10))
    closed = asyncio.Event()
    disconnect = asyncio.Event()
    frames = []
    chat = SimpleNamespace(finish=AsyncMock(), step_scope=nullcontext)
    seq = 0

    def event(name, data):
        nonlocal seq
        seq += 1
        return AiEvent(v=1, request_id=turn.request_id, seq=seq, type=name, data=data)

    async def engine(req):
        try:
            yield event("start", Start(conversation_id=123, message_id=124))
            if point == "waiting":
                disconnect.set()
                await asyncio.Future()
            yield event("delta", Delta(text="我先查一下"))
            yield event(
                "usage", UsageEvent(step=1, meter="actual", input_tokens=1, output_tokens=2)
            )
            yield event("tool_start", ToolStart(call_id="c1", route_key="GET /demo"))
            if point == "tool":
                disconnect.set()
                await asyncio.Future()
            yield event("tool_end", ToolEnd(call_id="c1", truncated=False))
            yield event("delta", Delta(text="正文\n"))
            yield event("delta", Delta(text="第二行"))
            yield event(
                "usage", UsageEvent(step=2, meter="unknown", input_tokens=None, output_tokens=None)
            )
            if point == "failed":
                yield event("error", Error(code=AiErrorCodes.INVALID_STREAM.code, state="failed"))
            elif point != "eof":
                yield event("done", Done(state="completed"))
                if point == "double":
                    yield event("done", Done(state="completed"))
        finally:
            closed.set()

    async def receive():
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            if point == "before":
                raise BrokenPipeError
        elif message["body"]:
            payload = decode(message["body"])
            frames.append(payload)
            if point == "first" and payload["type"] == "start":
                disconnect.set()
                await asyncio.Future()
            if payload["type"] in {"done", "error"}:
                chat.finish.assert_awaited_once()
                if point == "final":
                    raise BrokenPipeError

    response = ChatStream(turn, SimpleNamespace(stream=engine), chat, error_texts)
    assert response.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert response.headers["x-accel-buffering"] == "no"
    async with asyncio.timeout(2):
        if point in ("before", "final"):
            with pytest.raises(BrokenPipeError):
                await response({}, receive, send)
        else:
            await response({}, receive, send)
    assert not asyncio.all_tasks() - before
    if point != "before":
        assert closed.is_set()
        assert frames[0]["data"] == {"conversationId": "123", "messageId": "124"}
        assert [item["seq"] for item in frames] == list(range(1, len(frames) + 1))
    if point in ("normal", "final"):
        assert frames[-1]["type"] == "done"
        chat.finish.assert_awaited_once_with(turn, "completed", "正文\n第二行", None)
    elif point in ("failed", "eof", "double"):
        assert frames[-1]["type"] == "error"
        chat.finish.assert_awaited_once_with(turn, "failed", None, AiErrorCodes.INVALID_STREAM.code)
    else:
        chat.finish.assert_awaited_once_with(turn, "cancelled", None, None)


@pytest.mark.parametrize("blocked", ["head", "delta", "done", "empty", "waiting"])
async def test_stalled_send_uses_turn_deadline(blocked, error_texts):
    from datetime import datetime

    from framework.starter_ai.public import Proposal

    before = asyncio.all_tasks()
    turn = SimpleNamespace(request_id="b" * 32, limits=SimpleNamespace(turn_seconds=0.08))
    chat = SimpleNamespace(finish=AsyncMock(), step_scope=nullcontext)
    closed = asyncio.Event()
    stalled = asyncio.Event()

    async def events(req):
        try:
            frames = [
                ("start", Start(conversation_id=123, message_id=124)),
                ("delta", Delta(text="正文")),
                ("usage", UsageEvent(step=1, meter="actual", input_tokens=5, output_tokens=2)),
            ]
            if blocked == "waiting":
                frames.append(
                    (
                        "waiting",
                        Proposal(
                            id=123,
                            route_key="POST /demo",
                            summary="提交",
                            definition_hash="a" * 64,
                            argument_hash="b" * 64,
                            targets=(),
                            caution=None,
                            target_count=0,
                            preview=(),
                            expires_at=datetime(2030, 1, 1),
                        ),
                    )
                )
            else:
                frames.append(("done", Done(state="completed")))
            for seq, (name, data) in enumerate(frames, 1):
                yield AiEvent(v=1, request_id=req.request_id, seq=seq, type=name, data=data)
        finally:
            closed.set()

    async def send(message):
        if message["type"] == "http.response.start":
            name = "head"
        else:
            name = decode(message["body"])["type"] if message["body"] else "empty"
        if name == blocked:
            stalled.set()
            await asyncio.Future()

    response = ChatStream(turn, SimpleNamespace(stream=events), chat, error_texts)
    async with asyncio.timeout(2):
        with pytest.raises(TimeoutError):
            await response({}, asyncio.Future, send)
    assert stalled.is_set() and not asyncio.all_tasks() - before
    if blocked != "head":
        assert closed.is_set()
    if blocked == "waiting":
        chat.finish.assert_not_called()
    elif blocked in {"done", "empty"}:
        chat.finish.assert_awaited_once_with(turn, "completed", "正文", None)
    else:
        chat.finish.assert_awaited_once_with(turn, "failed", None, AiErrorCodes.TIMEOUT.code)


async def test_terminal_error_event_gets_public_text_and_safe_warning(error_texts):
    turn = SimpleNamespace(request_id="b" * 32, text="private-question")

    async def events(req):
        yield AiEvent(
            v=1,
            seq=1,
            request_id=req.request_id,
            type="start",
            data=Start(conversation_id=1, message_id=2),
        )
        yield AiEvent(
            v=1,
            seq=2,
            request_id=req.request_id,
            type="error",
            data=Error(code=1022014, state="failed"),
        )

    chat = SimpleNamespace(finish=AsyncMock())
    response = ChatStream(turn, SimpleNamespace(stream=events), chat, error_texts)
    records = []
    sink = logger.add(records.append, filter=ChatStream.__module__, level="WARNING")
    try:
        frames = [decode(frame) async for frame in response._frames()]
    finally:
        logger.remove(sink)
    (warning,) = records
    assert turn.request_id in warning and "1022014" in warning and "private-question" not in warning
    assert frames[-1]["data"] == {
        "state": "failed",
        "code": 1022014,
        "errorText": "模型服务拒绝了密钥，请管理员检查供应商的密钥和权限",
    }

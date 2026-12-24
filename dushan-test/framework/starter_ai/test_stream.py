import json
from unittest.mock import AsyncMock

import pytest

from framework.starter_ai.public import AiErrorCodes


async def test_sse_boundaries_unknown_fields_empty_choices_and_multiline(run, server):
    raw = (
        b': keepalive\r\n\r\ndata: {"choices": [], "usage": null}\r\n\r\n'
        b'data: {"choices": [\r\ndata: {"index":0,"delta":{"role":"assistant","reasoning_content":"private","content":null}}]}\r\n\r\n'
        + server.frame({"content": "甲", "extension": 123})
        + server.frame({"content": "乙"}, "stop")
        + server.end(None)
    )
    i = raw.index("甲".encode())
    server.enqueue(raw[:12], raw[12 : i + 1], raw[i + 1 : i + 2], raw[i + 2 : -1], raw[-1:])
    events = await run()
    assert [ev.type for ev in events] == ["start", "delta", "delta", "usage", "done"]
    assert "".join(ev.data.text for ev in events if ev.type == "delta") == "甲乙"
    assert events[-2].data.output_tokens == 2


@pytest.mark.parametrize(
    "body",
    [
        b"data: {\xff}\n\n",
        b"not-data\n\n",
        b"data: {}\n\n",
        b"data: []\n\n",
        b"data: [DONE]\n\n",
        b'data: {"choices":[],"choices":[]}\n\n',
        b"data: {broken}\n\n",
        b'data: {"choices":[{"index":0,"delta":{"refusal":"unavailable"}}]}\n\n',
        b'data: {"choices":[{"index":0,"delta":{"function_call":{}}}]}\n\n',
        b'data: {"choices":[{"index":0,"delta":{"content":123}}]}\n\n',
        b'data: {"choices":[{"index":0,"delta":{"content":"\\ud800"}}]}\n\n',
        b'data: {"choices":[{"index":0,"delta":{"content":"part"},"finish_reason":"length"}]}\n\n',
        b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n',
        b'data: {"choices":[{"index":0,"delta":{}},{"index":1,"delta":{}}]}\n\n',
        b'data: {"choices":[{"index":false,"delta":{}}]}\n\n',
        b'data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":1}]}}]}\n\n',
        b'data: {"choices":[],"usage":{"prompt_tokens":1,"completion_tokens":0}}\n\n',
        b"data: " + b" " * 65536,
        b":" + b"a" * 65535 + b"\n\n",
        b"data: \n\n",
    ],
    ids=lambda body: f"invalid-{len(body)}",
)
async def test_bad_frames_never_run_tools(body, run, server, spi):
    server.enqueue(body)
    events = await run()
    assert events[-1].data.code == AiErrorCodes.INVALID_STREAM.code
    visible = any(e.type == "delta" for e in events)
    assert events[-2].data.meter == ("estimated" if visible else "unknown")
    assert not spi.queries and not spi.prepared and not spi.dispatches


@pytest.mark.parametrize(
    "failure",
    [
        "eof",
        "no-finish",
        "no-done",
        "partial-done",
        "duplicate-done",
        "after-done",
        "usage-twice",
        "bad-counts",
        "wrong-finish",
    ],
)
async def test_truncated_or_ambiguous_tool_response(failure, server, run, spi):
    raw = server.search()
    before, end = raw.split(b'data: {"choices": []')
    endings = {
        "eof": before[: before.index(b"\n\n") + 2],
        "no-finish": raw.replace(b'"tool_calls"}]', b"null}]"),
        "no-done": raw.split(b"data: [DONE]")[0],
        "partial-done": raw[:-1],
        "duplicate-done": raw + server.end(None),
        "after-done": raw + server.answer(),
        "usage-twice": before
        + server.end((1, 2)).split(b"data: [DONE]")[0]
        + b'data: {"choices": []'
        + end,
        "bad-counts": raw.replace(b'"prompt_tokens": 20', b'"prompt_tokens": true'),
        "wrong-finish": raw.replace(b'"tool_calls"}]', b'"stop"}]'),
    }
    server.enqueue(endings[failure])
    events = await run()
    assert events[-1].data.code == AiErrorCodes.INVALID_STREAM.code
    assert not spi.queries and len(server.requests) == 1


async def test_multiple_writes_only_prepare_first_and_save_one_proposal(
    server, run, spi, monkeypatch
):
    save = AsyncMock(wraps=spi.save)
    monkeypatch.setattr(spi, "save", save)
    first = {
        "index": 0,
        "id": "one",
        "type": "function",
        "function": {"name": "t1_1", "arguments": '{"target":1}'},
    }
    other = {
        "index": 1,
        "id": "two",
        "type": "function",
        "function": {"name": "t1_1", "arguments": '{"target":2}'},
    }
    server.enqueue(server.search("更新"))
    server.enqueue(
        server.frame({"tool_calls": [first, other]}, "tool_calls") + server.end((60, 24))
    )
    events = await run()
    assert [e.type for e in events] == ["start", "usage", "search", "usage", "waiting"]
    assert events[-2].data.output_tokens == 24
    (prepared,) = spi.prepared
    assert prepared.call_id == "one" and prepared.arguments == {"target": 1}
    save.assert_awaited_once()
    assert save.await_args.args[1].normalized.body == {"target": 1}
    assert events[-1].data == spi.proposal and not spi.dispatches and not spi.reads
    assert len(server.requests) == 2


async def test_interleaved_calls_keep_only_index_zero_in_history(server, run, spi):
    server.enqueue(server.search())
    other = {
        "index": 1,
        "id": "discarded",
        "function": {"name": "search_tools", "arguments": "ignored"},
    }
    first = {"index": 0, "id": "one", "function": {"name": "t1_1", "arguments": '{"page":'}}
    last = {"index": 0, "function": {"arguments": "1}"}}
    server.enqueue(
        server.frame({"tool_calls": [other]})
        + server.frame({"tool_calls": [first, {"index": 1, "function": {"arguments": "ignored"}}]})
        + server.frame({"tool_calls": [last]}, "tool_calls")
        + server.end(None)
    )
    server.enqueue(server.answer())
    assert (await run())[-1].type == "done"
    assert len(spi.reads) == 1 and spi.queries == ["查询"]
    assert spi.reads[0].normalized.body == {"page": 1}
    history = server.requests[-1]["messages"]
    (sent,) = history[-2]["tool_calls"]
    assert sent["id"] == history[-1]["tool_call_id"] == "one"
    assert json.loads(sent["function"]["arguments"]) == {"page": 1}
    assert "discarded" not in str(history) and "ignored" not in str(history)


@pytest.mark.parametrize("bad", ["id", "name", "missing", "duplicate", "negative", "arguments"])
async def test_invalid_first_never_promotes_second(bad, server, run, spi):
    server.enqueue(server.search("更新"))
    first = {"index": 0, "id": "one", "function": {"name": "t1_1", "arguments": "{}"}}
    second = {**first, "index": 1, "id": "two"}
    calls = [first, second]
    if bad == "id":
        first["id"] = ""
    elif bad == "name":
        first["function"] = {"name": "bad name", "arguments": "{}"}
    elif bad == "missing":
        calls = [second]
    elif bad == "duplicate":
        second["index"] = 0
    elif bad == "negative":
        first["index"] = -1
    else:
        first["function"] = {"name": "t1_1", "arguments": "[]"}
    server.enqueue(server.frame({"tool_calls": calls}, "tool_calls") + server.end(None))
    if bad == "arguments":
        server.enqueue(server.answer())
    events = await run()
    if bad == "arguments":
        assert events[-1].type == "done"
        assert server.requests[-1]["messages"][-1]["tool_call_id"] == "one"
        assert "two" not in str(server.requests[-1]["messages"])
    else:
        assert events[-1].data.code in (1022003, 1022007) and len(server.requests) == 2
    assert not spi.prepared and spi.proposal is None and not spi.dispatches


async def test_truncation_keeps_same_frame_usage(server, run, spi):
    server.enqueue(
        b'data: {"choices":[{"index":0,"delta":{"content":"part"},"finish_reason":"length"}],'
        b'"usage":{"prompt_tokens":19,"completion_tokens":2}}\n\n'
    )
    events = await run()
    assert events[-1].data.code == AiErrorCodes.INVALID_STREAM.code
    usage = events[-2].data
    assert (usage.meter, usage.input_tokens, usage.output_tokens) == ("actual", 19, 2)
    assert not spi.queries and not spi.dispatches


async def test_fragmented_id_name_and_arguments(server, run, spi):
    def part(call_id, name, arguments, reason=None):
        return server.frame(
            {
                "tool_calls": [
                    {"index": 0, "id": call_id, "function": {"name": name, "arguments": arguments}}
                ]
            },
            reason,
        )

    server.enqueue(
        part("call_", None, None)
        + part("1", None, None)
        + part("1", "search_", None)
        + part(None, "tools", '{"que')
        + part(None, None, 'ry":"查询"}', "tool_calls")
        + server.end(None)
    )
    server.enqueue(server.answer())
    assert (await run())[-1].type == "done" and spi.queries == ["查询"]
    assert server.requests[-1]["messages"][-1]["tool_call_id"] == "call_11"


@pytest.mark.parametrize(
    "args",
    [
        "{}",
        "[]",
        '{"q":1',
        '{"query":"1","query":"2"}',
        '{"query":1e999}',
        '{"query":{"a":1,"a":2}}',
        '{"query":NaN}',
        '{"query":Infinity}',
        r'{"query":"\ud800"}',
        r'{"query":"ok","\ud800":1}',
        '{"query":" "}',
        '{"query":"x","extra":null}',
        '{"query":false}',
        json.dumps({"query": "x" * 65}),
        '{"query":"private-synthetic-value","extra":true}',
    ],
    ids=lambda args: f"args-{len(args)}",
)
async def test_unsafe_argument_json_and_query_shapes(args, run, server, spi):
    server.enqueue(server.call("search_tools", args))
    server.enqueue(server.search(call_id="c2"))
    server.enqueue(server.answer())
    events = await run()
    assert events[-1].type == "done" and spi.queries == ["查询"]
    assistant, tool = server.requests[1]["messages"][-2:]
    assert assistant["tool_calls"][0]["function"]["arguments"] == "{}"
    assert tool["tool_call_id"] == "c1"
    error = json.loads(tool["content"])
    assert (
        error.keys() == {"code", "reason"} and error["code"] == AiErrorCodes.INVALID_TOOL_CALL.code
    )
    assert "query" in error["reason"] or "json_object" in error["reason"]
    assert "private-synthetic-value" not in str(server.requests)


@pytest.mark.parametrize(
    "args,code", [("", 1022003), (json.dumps({"query": "x" * 16384}), 1022007)]
)
async def test_missing_or_oversized_argument_stream_is_terminal(args, code, run, server, spi):
    server.enqueue(server.call("search_tools", args))
    assert (await run())[-1].data.code == code
    assert len(server.requests) == 1 and not spi.queries


@pytest.mark.parametrize("oversized", ["text", "body"])
async def test_body_and_visible_text_byte_limits(oversized, server, run):
    if oversized == "text":
        chunk = server.frame({"content": "字" * 9000})
        server.enqueue(chunk * 3 + server.answer())
    else:
        server.enqueue((b":" + b"x" * 32765 + b"\n\n") * 32 + server.answer())
    assert (await run())[-1].data.code == AiErrorCodes.INVALID_STREAM.code


@pytest.mark.parametrize(
    ("status", "headers", "expected"),
    [
        (302, b"Location: http://inference.test:45340/unwanted\r\n", 1022016),
        (429, b"Retry-After: 0\r\n", 1022015),
        (401, b"", 1022014),
        (403, b"", 1022014),
        (402, b"", 1022015),
        (404, b"", 1022016),
        (503, b"", 1022002),
        (200, b"Content-Encoding: gzip\r\n", 1022003),
        (200, b"", 1022002),
    ],
)
async def test_no_redirect_retry_or_raw_error(status, headers, expected, server, run, spi):
    server.enqueue(
        b'data: {"error":{"message":"raw-provider-failure"}}\n\n', status=status, headers=headers
    )
    events = await run()
    assert events[-1].data.code == expected and len(server.requests) == 1
    assert "raw-provider-failure" not in repr(events) + repr(spi.finished_steps)


@pytest.mark.parametrize(
    "marker",
    [
        "<｜｜DSML｜｜ calls>",
        "<|other_namespace| tool_calls>",
        "<|function_call|>",
        "</｜x｜ CALLS>",
        "<|tool_calls_section_begin|>",
        "<｜｜new｜｜ calls",
    ],
)
@pytest.mark.parametrize("fragmented", [False, True])
async def test_control_tags_never_become_answer_deltas(marker, fragmented, server, spi, run):
    spi.limits = spi.limits.model_copy(update={"max_steps": 1})
    pieces = list(marker) if fragmented else [marker]
    server.enqueue(
        server.frame({"content": "已查到岗位数量。"})
        + b"".join(server.frame({"content": piece}) for piece in pieces)
        + server.frame({}, "stop")
        + server.end((10, 8))
    )
    events = await run()
    assert [e.type for e in events] == ["start", "delta", "usage", "error"]
    assert events[1].data.text == "已查到岗位数量。"
    assert events[-1].data.code == AiErrorCodes.INVALID_STREAM.code
    assert len(server.requests) == 1 and server.requests[0]["tool_choice"] == "none"
    assert spi.finished_steps[0][1].state == "failed" and not spi.queries


async def test_call_markup_with_arguments_in_one_frame_is_never_dispatched(server, spi, run):
    server.enqueue(
        server.answer(
            '<｜｜any｜｜ calls><invoke name="search_tools">private-synthetic-argument</invoke></｜｜any｜｜ calls>'
        )
    )
    events = await run()
    assert [e.type for e in events] == ["start", "usage", "error"]
    assert events[-1].data.code == AiErrorCodes.INVALID_STREAM.code
    assert "private-synthetic-argument" not in repr(events) + repr(spi.finished_steps)
    assert not spi.queries and not spi.prepared and not spi.dispatches


@pytest.mark.parametrize(
    "answer",
    [
        "Two calls today. Total < 5 and > 1.",
        "HTML <strong>calls</strong> and <calls>three</calls>.",
        "A | B <|end|> <｜｜example｜｜ callbacks> <|recalls|> 2 < 3",
        "比值 <",
        "结尾为 </",
        "甲<|乙",
    ],
)
async def test_ordinary_text_is_preserved_across_partial_tags(answer, run, server):
    server.enqueue(
        b"".join(server.frame({"content": piece}) for piece in answer)
        + server.frame({}, "stop")
        + server.end(None)
    )
    events = await run()
    assert events[-1].type == "done"
    assert "".join(e.data.text for e in events if e.type == "delta") == answer
    assert events[-2].data.output_tokens == (len(answer.encode()) + 2) // 3

import asyncio
from contextlib import aclosing, asynccontextmanager

import pytest

from framework.starter_ai.public import AiErrorCodes


@pytest.mark.parametrize("stage", ["headers", "first", "partial", "aclose", "arguments"])
async def test_cancel_model_closes_socket_and_settles_once(stage, engine, server, spi):
    before = asyncio.all_tasks()
    if stage == "headers":
        server.enqueue(hold_headers=True)
    elif stage == "first":
        server.enqueue(stall=True)
    elif stage == "arguments":
        server.enqueue(server.search().split(b"data: [DONE]")[0], stall=True)
    else:
        server.enqueue(server.frame({"content": "部分"}), stall=True)
    visible = asyncio.Event()

    async def consume():
        async with aclosing(engine.stream(spi.turn)) as stream:
            async for event in stream:
                if event.type == "delta":
                    visible.set()
                    if stage == "aclose":
                        return

    task = asyncio.create_task(consume())
    async with asyncio.timeout(3):
        await server.waiting.wait()
        if stage in {"partial", "aclose"}:
            await visible.wait()
        if stage == "aclose":
            await task
        else:
            task.cancel("disconnect")
            with pytest.raises(asyncio.CancelledError):
                await task
        await server.disconnected.wait()
    assert not spi.active and not spi.queries and not spi.prepared
    assert spi.started_steps == [1] and len(spi.finished_steps) == 1
    assert spi.finished_steps[0][1].state == "cancelled"
    assert not server.writers and not server.tasks
    # Windows 每接入一条连接就启动新的 accept 任务。先关闭测试监听，再核对任务差集。
    server.listener.close()
    await server.listener.wait_closed()
    extra = asyncio.all_tasks() - before
    if extra:
        _, pending = await asyncio.wait(extra, timeout=1)
        assert not pending
    assert not asyncio.all_tasks() - before


@pytest.mark.parametrize("stage", ["limits", "open", "start", "search", "prepare", "read", "save"])
async def test_cancel_during_spi_stops_and_releases(stage, engine, server, spi, monkeypatch):
    entered = asyncio.Event()
    released = asyncio.Event()

    async def block(*args):
        try:
            entered.set()
            await asyncio.Future()
        finally:
            released.set()

    @asynccontextmanager
    async def wait_open(turn):
        await block()
        yield spi.target

    if stage == "open":
        monkeypatch.setattr(spi, "open_model", wait_open)
    else:
        method = {
            "limits": "load_limits",
            "start": "started",
            "read": "execute_read",
            "search": "search",
            "prepare": "prepare",
            "save": "save",
        }[stage]
        monkeypatch.setattr(spi, method, block)
    if stage in {"search", "prepare", "read", "save"}:
        server.enqueue(server.search("更新" if stage == "save" else "查询"))
        server.enqueue(server.call("t1_1", {}, "c2"))

    async def consume():
        return [e async for e in engine.stream(spi.turn)]

    task = asyncio.create_task(consume())
    async with asyncio.timeout(3):
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert released.is_set() and spi.active == 0 and not spi.dispatches
    assert spi.started_steps == [step for step, _ in spi.finished_steps]
    assert len(server.requests) == len(spi.finished_steps)


async def test_cancel_while_finishing_usage_drains_bounded_cleanup(
    engine, spi, server, monkeypatch
):
    server.enqueue(server.answer())
    entered = asyncio.Event()
    finish = asyncio.Event()
    original = spi.finished

    async def settle(*args):
        entered.set()
        await finish.wait()
        await original(*args)

    monkeypatch.setattr(spi, "finished", settle)

    async def consume():
        return [e async for e in engine.stream(spi.turn)]

    task = asyncio.create_task(consume())
    async with asyncio.timeout(3):
        await entered.wait()
        task.cancel()
        await asyncio.sleep(0)
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert not spi.active and len(spi.finished_steps) == 1


@pytest.mark.parametrize("stage", ["start", "search", "tool_start", "usage", "done", "waiting"])
async def test_downstream_stops_on_event(stage, spi, server, engine):
    if stage == "done":
        server.enqueue(server.answer())
    else:
        server.enqueue(server.search("更新" if stage == "waiting" else "查询"))
        server.enqueue(server.call("t1_1", {}, "c2"))
    async with aclosing(engine.stream(spi.turn)) as stream:
        async for event in stream:
            if event.type == stage:
                break
    assert event.type == stage
    assert spi.active == 0 and not spi.dispatches and not spi.reads
    assert (spi.proposal is not None) == (stage == "waiting")
    if stage == "start":
        assert not server.requests


async def test_deadline_includes_no_output_wait(engine, server, spi):
    server.enqueue(stall=True)
    async with asyncio.timeout(13):
        events = [e async for e in engine.stream(spi.turn)]
        await server.disconnected.wait()
    assert events[-1].data.code == AiErrorCodes.TIMEOUT.code
    assert spi.finished_steps[0][1].error_code == AiErrorCodes.TIMEOUT.code
    assert not spi.active and not server.tasks and len(server.requests) == 1


async def test_read_deadline_releases_spi_no_synthetic_tool_result(run, spi, server, monkeypatch):
    spi.limits = spi.limits.model_copy(update={"tool_seconds": 1})
    server.enqueue(server.search())
    server.enqueue(server.call("t1_1", {}, "c2"))
    released = asyncio.Event()

    async def block(call):
        try:
            await asyncio.Future()
        finally:
            released.set()

    monkeypatch.setattr(spi, "execute_read", block)
    events = await run()
    assert released.is_set() and len(server.requests) == 2
    assert events[-2].type == "tool_start" and events[-1].data.code == AiErrorCodes.TIMEOUT.code

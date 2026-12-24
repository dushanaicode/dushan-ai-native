import asyncio
import json
import time
from collections import Counter
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from starlette.websockets import WebSocket, WebSocketState

from fixtures.config_factory import ConfigFactory
from framework.starter_security.definitions.constants.security_error_codes import SecurityErrorCodes
from framework.starter_security.exception.security_exception import SecurityException
from framework.starter_websocket.config.websocket_settings import WebSocketSettings
from framework.starter_websocket.core.online_registry import OnlineRegistry
from framework.starter_websocket.core.redis_socket_transport import RedisSocketTransport
from framework.starter_websocket.core.socket_codec import SocketCodec
from framework.starter_websocket.core.socket_connection import SocketConnection
from framework.starter_websocket.core.websocket_runtime import WebSocketRuntime
from framework.starter_websocket.core.websocket_service import WebSocketService
from framework.starter_websocket.definitions.constants.websocket_error_codes import (
    WebSocketErrorCodes,
)
from framework.starter_websocket.exception.websocket_exception import WebSocketException
from framework.starter_websocket.model.socket_message import SocketMessage

pytestmark = pytest.mark.unit


async def test_heartbeat_waits_for_individual_deadlines_and_closes_denied_session():
    now = time.monotonic()
    checks = []

    def connection(delay):
        return SimpleNamespace(
            phase="active",
            next_refresh=now + delay,
            validated_at=now,
            last_activity=now,
            heartbeat_at=now + 10,
            awaiting_pong=False,
            request_close=Mock(),
        )

    first, second = connection(0), connection(0.1)

    async def refresh(conn):
        checks.append((conn, time.monotonic()))
        if conn is second:
            runtime.phase = "closing"
            raise TimeoutError()
        conn.validated_at = time.monotonic()

    runtime = SimpleNamespace(
        application=SimpleNamespace(wait_until_ready=AsyncMock()),
        phase="ready",
        settings=SimpleNamespace(
            authorization_refresh_seconds=0.3,
            authorization_concurrency=2,
            heartbeat_interval_seconds=10,
            heartbeat_timeout_seconds=30,
        ),
        connections={"later": second, "earlier": first},
        _heartbeat_changed=asyncio.Event(),
        authenticator=SimpleNamespace(refresh=refresh),
    )
    await asyncio.wait_for(WebSocketRuntime._heartbeats(runtime), 1)
    assert [conn for conn, _ in checks] == [first, second]
    assert checks[1][1] >= second.next_refresh - 0.005
    assert first.next_refresh == first.validated_at + 0.3
    first.request_close.assert_not_called()
    assert second.request_close.call_args.args[0] == 4001


@pytest.fixture
async def heartbeat_clock(monkeypatch):
    loop = asyncio.get_running_loop()
    tick = 0
    clock = SimpleNamespace(monotonic=lambda: tick / 100, time=time.time)
    monkeypatch.setattr(loop, "time", clock.monotonic)
    monkeypatch.setattr("framework.starter_websocket.core.websocket_runtime.time", clock)
    monkeypatch.setattr("framework.starter_websocket.core.socket_connection.time", clock)
    tasks = []

    async def advance(seconds):
        nonlocal tick
        while tick < round(seconds * 100):
            tick += 1
            # 依次让到期计时器、调度、收发与复核任务运行，不依赖墙钟或机器速度。
            for _ in range(5):
                await asyncio.sleep(0)

    def start(refresh, **settings):
        config = ConfigFactory.values()["config"]["models"]["websocket"]
        config.update(authorization_refresh_seconds=10, authorization_timeout_seconds=2)
        config.update(settings)
        options = WebSocketSettings.model_validate(config)
        runtime = SimpleNamespace(
            application=SimpleNamespace(wait_until_ready=AsyncMock()),
            phase="ready",
            settings=options,
            connections={},
            authenticator=SimpleNamespace(refresh=refresh),
            codec=SocketCodec(options),
            online=None,
            remove=AsyncMock(),
            record_error=Mock(),
            _heartbeat_changed=asyncio.Event(),
        )
        tasks.append(asyncio.create_task(WebSocketRuntime._heartbeats(runtime)))

        def connect(delay, *, close_socket=None):
            incoming, frames = asyncio.Queue(), []
            handshake = Mock(allowed_events=set(), validated_at=loop.time())
            handshake.session.expires_at.timestamp.return_value = time.time() + 120

            async def send(text):
                frames.append((json.loads(text)["type"], loop.time()))

            socket = SimpleNamespace(
                receive=incoming.get,
                send_text=send,
                close=close_socket,
                client_state=WebSocketState.CONNECTED,
                application_state=WebSocketState.CONNECTED,
            )
            conn = SocketConnection(runtime, socket, handshake)
            conn.phase = "active"
            conn.next_refresh = conn.validated_at + delay

            def close(code, error=None):
                conn.phase, conn.close_code, conn.error = "draining", code, error

            if close_socket is None:
                conn.request_close = close
            runtime.connections[conn.id] = conn
            conn.reader = asyncio.create_task(conn._read())
            conn.sender = asyncio.create_task(conn._send())
            tasks.extend([conn.reader, conn.sender])
            runtime._heartbeat_changed.set()
            return conn, incoming, frames

        return connect

    try:
        yield start, advance
    finally:
        for task in tasks:
            task.cancel()
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                raise result


@pytest.mark.parametrize("denied", [False, True])
async def test_refresh_across_cutoff_uses_free_slot(heartbeat_clock, denied):
    start, advance = heartbeat_clock
    starts = {}

    async def refresh(conn):
        now = asyncio.get_running_loop().time()
        calls = starts.setdefault(conn.id, [])
        calls.append(now)
        await asyncio.sleep(0.02 if len(calls) == 1 else 1.9)
        if denied and conn is second and len(calls) == 2:
            raise PermissionError()
        conn.validated_at = now

    connect = start(
        refresh,
        max_connections=2,
        authorization_concurrency=2,
        heartbeat_interval_seconds=13,
        heartbeat_timeout_seconds=90,
    )
    await advance(0.5)
    first, _, _ = connect(9.4)
    second, incoming, frames = connect(9.6)
    await advance(22.1)
    if denied:
        assert second.close_code == 4001 and isinstance(second.error, PermissionError)
    else:
        await advance(23.3)
        incoming.put_nowait({"type": "websocket.receive", "text": '{"type":"ping"}'})
        await advance(23.32)
        assert second.current and second.phase == "active"
        assert frames[-1][0] == "pong"
    assert starts[first.id] == pytest.approx([9.9, 19.9], abs=0.03)
    assert starts[second.id] == pytest.approx([10.1, 20.1], abs=0.03)


async def test_refresh_limit_reuses_one_slot_while_another_is_busy(heartbeat_clock):
    start, advance = heartbeat_clock
    started = []
    release = asyncio.Event()

    async def refresh(conn):
        started.append(conn)
        now = asyncio.get_running_loop().time()
        if conn is first:
            await release.wait()
        else:
            await asyncio.sleep(0.5)
        conn.validated_at = now

    connect = start(
        refresh,
        max_connections=3,
        authorization_concurrency=2,
        heartbeat_interval_seconds=16,
        heartbeat_timeout_seconds=30,
    )
    await advance(0.5)
    first, _, _ = connect(5)
    second, _, _ = connect(5.1)
    third, _, _ = connect(5.2)
    await advance(6)
    assert started == [first, second]
    await advance(6.2)
    assert started == [first, second, third]
    release.set()
    await advance(7)
    assert started == [first, second, third]


async def test_ping_deadline_before_idle_close_and_after_pong(heartbeat_clock):
    start, advance = heartbeat_clock

    async def refresh(conn):
        now = asyncio.get_running_loop().time()
        await asyncio.sleep(0.02)
        conn.validated_at = now

    connect = start(
        refresh,
        max_connections=1000,
        authorization_concurrency=256,
        heartbeat_interval_seconds=19,
        heartbeat_timeout_seconds=22,
    )
    await advance(0.5)
    conn, incoming, frames = connect(7)
    await advance(19.52)
    assert frames == [("ping", pytest.approx(19.5, abs=0.02))]
    incoming.put_nowait({"type": "websocket.receive", "text": '{"type":"pong"}'})
    await advance(38.6)
    assert conn.phase == "active"
    assert frames[1:] == [("ping", pytest.approx(38.53, abs=0.03))]
    await advance(41.5)
    assert conn.phase == "active"
    await advance(41.6)
    assert conn.phase == "draining" and conn.close_code == 1001


@pytest.mark.parametrize("result", ["denied", "timeout", "allowed"])
async def test_idle_close_waits_for_inflight_refresh_with_busy_handler(heartbeat_clock, result):
    start, advance = heartbeat_clock
    loop = asyncio.get_running_loop()
    checks, closed = [], []

    async def refresh(conn):
        started = loop.time()
        checks.append(started)
        if len(checks) == 9:
            await asyncio.sleep(1.9)
            if result == "denied":
                raise PermissionError()
            if result == "timeout":
                raise TimeoutError()
        else:
            await asyncio.sleep(0.02)
        conn.validated_at = started

    async def close(code):
        closed.append((code, loop.time()))

    async def handle(*args):
        await asyncio.sleep(110)

    connect = start(
        refresh,
        heartbeat_interval_seconds=30,
        heartbeat_timeout_seconds=90,
        shutdown_seconds=10,
        handler_timeout_seconds=120,
    )
    await advance(0.5)
    conn, incoming, frames = connect(9.7, close_socket=close)
    conn.runtime.registry = SimpleNamespace(
        handlers={}, audience=lambda value: SimpleNamespace(policy=None)
    )
    conn.runtime.security = SimpleNamespace(run_session_reference=handle)
    conn.processors.append(asyncio.create_task(conn._process()))
    incoming.put_nowait({"type": "websocket.receive", "text": '{"type":"busy"}'})
    await asyncio.sleep(0)
    await advance(90.6)
    phase_at_idle = conn.phase
    assert conn.active_handlers == 1
    await advance(102.3)
    assert frames == [("ping", pytest.approx(30.5, abs=0.03))]
    assert len(checks) == 9 and checks[-1] == pytest.approx(90.2, abs=0.03)
    if result == "allowed":
        assert closed == [(1001, pytest.approx(102.1, abs=0.05))]
    else:
        assert closed == [(4001, pytest.approx(92.1, abs=0.05))]
    assert phase_at_idle == "active"
    assert conn.closed.is_set() and conn.active_handlers == 0


@pytest.mark.parametrize(("slow_frame", "reply"), [("pong", True), ("ping", True), ("pong", False)])
async def test_pong_budget_starts_when_ping_is_sent(heartbeat_clock, slow_frame, reply):
    start, advance = heartbeat_clock
    loop = asyncio.get_running_loop()
    closed = []

    async def refresh(conn):
        started = loop.time()
        await asyncio.sleep(0.02)
        conn.validated_at = started

    async def close(code):
        closed.append((code, loop.time()))

    connect = start(
        refresh,
        heartbeat_interval_seconds=19,
        heartbeat_timeout_seconds=22,
        send_timeout_seconds=5,
    )
    await advance(0.5)
    conn, incoming, frames = connect(9.7, close_socket=close)
    send = conn.websocket.send_text

    async def delayed_send(text):
        if json.loads(text)["type"] == slow_frame:
            await asyncio.sleep(3.6 if slow_frame == "pong" else 3.2)
        await send(text)

    conn.websocket.send_text = delayed_send
    if slow_frame == "pong":
        await advance(19.1)
        assert conn.enqueue(SocketMessage(type="pong"), builtin=True)
        await asyncio.sleep(0)
    await advance(22.75)
    assert frames[-1] == ("ping", pytest.approx(22.7, abs=0.02))
    if reply:
        incoming.put_nowait({"type": "websocket.receive", "text": '{"type":"pong"}'})
        await asyncio.sleep(0)
    await advance(25.8)
    if reply:
        assert not closed and conn.phase == "active" and not conn.awaiting_pong
        assert conn.last_activity == pytest.approx(22.75, abs=0.01)
    else:
        assert closed == [(1001, pytest.approx(25.7, abs=0.03))]


async def call(awaitable):
    return await awaitable


async def test_transport_reconnect_survives_cleanup_and_subscribe_failures():
    errors = []
    consumed = asyncio.Event()

    async def receive(**kwargs):
        consumed.set()
        await asyncio.Future()

    initial = SimpleNamespace(
        get_message=AsyncMock(side_effect=OSError("read")),
        aclose=AsyncMock(side_effect=OSError("cleanup")),
    )
    replacement = SimpleNamespace(
        subscribe=AsyncMock(),
        get_message=AsyncMock(return_value={"type": "subscribe"}),
        aclose=AsyncMock(),
    )
    runtime = SimpleNamespace(
        settings=SimpleNamespace(
            command_timeout_seconds=0.1, transport_poll_seconds=0.001, transport_restart_seconds=0
        ),
        call=call,
        record_error=errors.append,
    )
    client = SimpleNamespace(pubsub=Mock(side_effect=[OSError("subscribe"), replacement]))
    transport = RedisSocketTransport(runtime, client, "channel")
    transport.subscription, transport.running, transport.connected = initial, True, True

    async def messages(**kwargs):
        replacement.get_message = receive
        return {"type": "subscribe"}

    replacement.get_message = messages
    transport.task = asyncio.create_task(transport._run())
    try:
        await asyncio.wait_for(consumed.wait(), 1)
        assert transport.connected and transport.reconnects == 1
        assert [str(error) for error in errors] == ["read", "cleanup", "subscribe"]
    finally:
        await transport.close()
    assert not transport.connected and transport.subscription is None


async def test_registry_remove_failure_preserves_local_cleanup_and_notification():
    connection = SimpleNamespace(
        id="c",
        session=SimpleNamespace(account_id="m"),
        information=object(),
        peak_inbound=2,
        peak_outbound=3,
        close_code=1001,
    )
    errors = []
    runtime = SimpleNamespace(
        connections={"c": connection},
        member_counts=Counter({"m": 1}),
        _member_key=lambda item: "m",
        peak_inbound=0,
        peak_outbound=0,
        online=SimpleNamespace(remove=AsyncMock(side_effect=OSError())),
        notify=AsyncMock(),
        call=call,
        record_error=errors.append,
    )
    await WebSocketRuntime.remove(runtime, connection)
    assert not runtime.connections and not runtime.member_counts
    assert len(errors) == 1
    runtime.notify.assert_awaited_once_with("disconnected", connection.information, 1001)


async def test_broken_listener_audience_is_isolated():
    good = SimpleNamespace(audience="test", connected=AsyncMock())

    async def isolated(callback):
        return await callback()

    runtime = SimpleNamespace(
        listeners=(object(), good),
        listener_failures=0,
        record_error=Mock(),
        call=call,
        application=SimpleNamespace(tasks=SimpleNamespace(run_isolated=isolated)),
    )
    information = SimpleNamespace(audience="test")
    await WebSocketRuntime.notify(runtime, "connected", information)
    assert runtime.listener_failures == 1
    good.connected.assert_awaited_once_with(information)


@pytest.mark.parametrize("translation_fails", [False, True])
def test_unknown_error_uses_internal_code_and_translation_failure_keeps_safe_text(
    translation_fails,
):
    connection = SocketConnection.__new__(SocketConnection)
    translator = Mock()
    translator.translate_any_scope.return_value = "translated"
    if translation_fails:
        translator.translate_any_scope.side_effect = ValueError("private template")
    connection.runtime = SimpleNamespace(translator=translator, record_error=Mock())
    connection.language = "en-US"
    connection.enqueue = Mock()
    connection.error_message(RuntimeError("private exception"))
    message = connection.enqueue.call_args.args[0]
    assert message.payload["code"] == WebSocketErrorCodes.INTERNAL.code
    assert message.payload["message"] == (
        WebSocketErrorCodes.INTERNAL.description if translation_fails else "translated"
    )
    assert WebSocketException(WebSocketErrorCodes.INTERNAL).is_system_error


async def test_sender_outside_wire_contract_is_policy_error():
    service = WebSocketService()
    runtime = SimpleNamespace(
        registry=SimpleNamespace(
            event_payload=lambda *args: SimpleNamespace(model_dump=lambda **kw: {})
        ),
        codec=SocketCodec(SimpleNamespace(max_message_bytes=4096)),
    )
    service._authorize = AsyncMock(
        return_value=(runtime, SimpleNamespace(account_id="invalid account"))
    )
    with pytest.raises(WebSocketException) as caught:
        await service.send(SimpleNamespace(audience="test"), SocketMessage(type="event"))
    assert caught.value.error_code is WebSocketErrorCodes.POLICY


@pytest.mark.parametrize(("code", "frames"), [(4001, 0), (1001, 1)])
async def test_close_during_projection_only_drains_on_shutdown(code, frames):
    settings = SimpleNamespace(
        inbound_queue_size=1,
        outbound_queue_size=1,
        heartbeat_interval_seconds=30,
        send_timeout_seconds=1,
        shutdown_seconds=1,
        max_message_bytes=4096,
    )
    runtime = SimpleNamespace(
        settings=settings, online=None, codec=SocketCodec(settings), remove=AsyncMock()
    )
    handshake = Mock(allowed_events={"im-message"}, validated_at=time.monotonic())
    handshake.session.expires_at.timestamp.return_value = time.time() + 60
    websocket = AsyncMock()
    connection = SocketConnection(runtime, websocket, handshake)
    querying, resume = asyncio.Event(), asyncio.Event()

    async def project(message):
        querying.set()
        await resume.wait()
        return message

    connection._project = project
    connection.phase = "active"
    assert connection.enqueue(SocketMessage(type="im-message"))
    connection.reader = asyncio.create_task(asyncio.Event().wait())
    connection.sender = asyncio.create_task(connection._send())
    try:
        await asyncio.wait_for(querying.wait(), 1)
        closing = connection.request_close(code)
        resume.set()
        await asyncio.wait_for(closing, 2)
        assert websocket.send_text.await_count == frames
        websocket.close.assert_awaited_once_with(code)
    finally:
        resume.set()
        await connection.close()


async def test_error_close_flushes_queued_frame_within_send_budget():
    connection = SocketConnection.__new__(SocketConnection)
    connection.runtime = SimpleNamespace(
        settings=SimpleNamespace(send_timeout_seconds=0.2), remove=AsyncMock(), record_error=Mock()
    )
    connection.websocket = SimpleNamespace(
        client_state=WebSocketState.CONNECTED,
        application_state=WebSocketState.CONNECTED,
        close=AsyncMock(),
    )
    connection.reader, connection.processors, connection.close_code = None, [], 1013
    connection.inbound, connection.outbound, connection.closed = (
        asyncio.Queue(),
        asyncio.Queue(),
        asyncio.Event(),
    )
    connection.outbound.put_nowait("error")
    sent = []

    async def sender():
        sent.append(await connection.outbound.get())
        await asyncio.sleep(0)
        connection.outbound.task_done()
        await asyncio.Future()

    connection.sender = asyncio.create_task(sender())
    await connection._close()
    assert sent == ["error"] and connection.closed.is_set()
    connection.websocket.close.assert_awaited_once_with(1013)


@pytest.mark.parametrize(
    "error_code", [WebSocketErrorCodes.UNKNOWN_TYPE, WebSocketErrorCodes.INTERNAL]
)
async def test_client_rejection_does_not_create_server_error_log(error_code):
    connection = SocketConnection.__new__(SocketConnection)

    async def reject(*args):
        raise WebSocketException(error_code)

    connection.audience = "test"
    connection.session = object()
    connection.runtime = SimpleNamespace(
        settings=SimpleNamespace(handler_timeout_seconds=0.1),
        record_error=Mock(),
        registry=SimpleNamespace(
            handlers={}, audience=lambda name: SimpleNamespace(policy=object())
        ),
        security=SimpleNamespace(run_session_reference=reject),
    )
    connection.inbound, connection.active_handlers = asyncio.Queue(), 0
    connection.error_message = Mock()
    connection.inbound.put_nowait(SocketMessage(type="unknown"))
    task = asyncio.create_task(connection._process())
    try:
        await asyncio.wait_for(connection.inbound.join(), 1)
        assert connection.runtime.record_error.call_count == int(
            error_code is WebSocketErrorCodes.INTERNAL
        )
        assert connection.error_message.call_count == 1
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_handshake_rejection_close_failure_is_recorded():
    async def send(message):
        raise OSError("disconnected before accept")

    websocket = WebSocket({"type": "websocket"}, AsyncMock(), send)
    runtime = WebSocketRuntime.__new__(WebSocketRuntime)
    runtime.settings = SimpleNamespace(command_timeout_seconds=0.1)
    runtime.record_error = Mock()
    await runtime._reject(websocket, 4001)
    assert runtime.record_error.call_count == 1


async def test_received_disconnect_does_not_echo_reserved_close_code():
    connection = SocketConnection.__new__(SocketConnection)
    websocket = WebSocket(
        {"type": "websocket"},
        AsyncMock(return_value={"type": "websocket.disconnect", "code": 1006}),
        AsyncMock(),
    )
    websocket.client_state = websocket.application_state = WebSocketState.CONNECTED
    event = await websocket.receive()
    connection.websocket = websocket
    connection.runtime = SimpleNamespace(remove=AsyncMock(), record_error=Mock())
    connection.reader, connection.sender, connection.processors = None, None, []
    connection.close_code = event["code"]
    connection.inbound, connection.outbound, connection.closed = (
        asyncio.Queue(),
        asyncio.Queue(),
        asyncio.Event(),
    )
    await connection._close()
    websocket._send.assert_not_awaited()


async def test_cancel_during_resubscribe_bounds_remaining_subscription_close():
    entered = asyncio.Event()

    async def subscribe(*args):
        entered.set()
        await asyncio.Future()

    async def blocked_close():
        await asyncio.Future()

    replacement = SimpleNamespace(subscribe=subscribe, aclose=AsyncMock(side_effect=blocked_close))
    runtime = SimpleNamespace(
        settings=SimpleNamespace(
            command_timeout_seconds=0.03, transport_poll_seconds=0.001, transport_restart_seconds=0
        ),
        record_error=Mock(),
    )
    runtime.call = lambda awaitable: WebSocketRuntime.call(runtime, awaitable)
    transport = RedisSocketTransport(runtime, SimpleNamespace(pubsub=lambda **kw: replacement), "c")
    transport.subscription = SimpleNamespace(
        get_message=AsyncMock(side_effect=OSError("read")), aclose=AsyncMock()
    )
    transport.running = transport.connected = True
    transport.task = asyncio.create_task(transport._run())
    try:
        await asyncio.wait_for(entered.wait(), 1)
        with pytest.raises(ExceptionGroup) as caught:
            await asyncio.wait_for(transport.close(), 1)
        assert len(caught.value.exceptions) == 1
        assert isinstance(caught.value.exceptions[0], TimeoutError)
        assert transport.task.cancelled()
        assert not transport.connected and not transport.running
        assert transport.subscription is None
        replacement.aclose.assert_awaited_once()
    finally:
        transport.task.cancel()
        await asyncio.gather(transport.task, return_exceptions=True)


async def test_local_delivery_failure_does_not_restart_subscription():
    consumed = asyncio.Event()

    async def wait_message(**kwargs):
        consumed.set()
        await asyncio.Future()

    subscription = SimpleNamespace(aclose=AsyncMock())

    async def first_message(**kwargs):
        subscription.get_message = wait_message
        return {"data": "envelope"}

    subscription.get_message = first_message
    runtime = SimpleNamespace(
        settings=SimpleNamespace(transport_poll_seconds=0.001),
        call=call,
        codec=SimpleNamespace(decode_delivery=Mock(return_value=object())),
        receive_delivery=Mock(side_effect=ValueError("local delivery")),
        record_error=Mock(),
    )
    transport = RedisSocketTransport(runtime, Mock(), "c")
    transport.subscription, transport.running, transport.connected = subscription, True, True
    transport.task = asyncio.create_task(transport._run())
    try:
        await asyncio.wait_for(consumed.wait(), 1)
        assert transport.connected and transport.reconnects == 0
        assert runtime.record_error.call_count == 1
    finally:
        await transport.close()


@pytest.mark.parametrize("translation_fails", [False, True])
@pytest.mark.parametrize("code", [SecurityErrorCodes.DENIED, SecurityErrorCodes.REVOKED])
def test_security_error_preserves_code_without_exposing_detail(code, translation_fails):
    connection = SocketConnection.__new__(SocketConnection)
    translator = Mock()
    translator.translate_any_scope.return_value = "public translation"
    if translation_fails:
        translator.translate_any_scope.side_effect = ValueError("private translation failure")
    connection.runtime = SimpleNamespace(translator=translator, record_error=Mock())
    connection.language, connection.enqueue = "en-US", Mock()
    connection.error_message(SecurityException(code, detail="private permission state"), "r")
    message = connection.enqueue.call_args.args[0]
    assert message.request_id == "r"
    assert message.payload == {
        "code": code.code,
        "message": code.description if translation_fails else "public translation",
    }
    assert connection.runtime.record_error.call_count == int(translation_fails)


@pytest.mark.parametrize("format_failed", [False, True])
def test_websocket_explicit_text_and_format_failure_do_not_retranslate(format_failed):
    error = WebSocketException(
        WebSocketErrorCodes.POLICY,
        msg="public {}" if format_failed else "public {literal}",
        format_args=() if format_failed else None,
    )
    connection = SocketConnection.__new__(SocketConnection)
    connection.runtime = SimpleNamespace(translator=Mock(), record_error=Mock())
    connection.language, connection.enqueue = "en-US", Mock()
    connection.error_message(error)
    assert connection.enqueue.call_args.args[0].payload == {
        "code": WebSocketErrorCodes.POLICY.code,
        "message": WebSocketErrorCodes.POLICY.description if format_failed else "public {literal}",
    }
    connection.runtime.translator.translate_any_scope.assert_not_called()


@pytest.mark.parametrize("translation_fails", [False, True])
def test_websocket_explicit_translation_key_and_arguments(translation_fails):
    error = WebSocketException(
        WebSocketErrorCodes.POLICY,
        msg="public {}",
        message_key="test.rejection",
        format_args=("reason",),
    )
    connection = SocketConnection.__new__(SocketConnection)
    translator = Mock()
    translator.translate_any_scope.return_value = "translated reason"
    if translation_fails:
        translator.translate_any_scope.side_effect = ValueError("template failure")
    connection.runtime = SimpleNamespace(translator=translator, record_error=Mock())
    connection.language, connection.enqueue = "en-US", Mock()
    connection.error_message(error)
    translator.translate_any_scope.assert_called_once_with(
        "test.rejection", "en-US", default="public reason", args=["reason"]
    )
    assert connection.enqueue.call_args.args[0].payload == {
        "code": WebSocketErrorCodes.POLICY.code,
        "message": "public reason" if translation_fails else "translated reason",
    }


@pytest.mark.parametrize("code", [1009, 1013, 4001])
async def test_error_flush_timeout_still_closes_and_removes_connection(code):
    connection = SocketConnection.__new__(SocketConnection)
    connection.runtime = SimpleNamespace(
        settings=SimpleNamespace(send_timeout_seconds=0.03), remove=AsyncMock(), record_error=Mock()
    )
    connection.websocket = SimpleNamespace(
        client_state=WebSocketState.CONNECTED,
        application_state=WebSocketState.CONNECTED,
        close=AsyncMock(),
    )
    connection.reader, connection.processors, connection.close_code = None, [], code
    connection.inbound, connection.outbound, connection.closed = (
        asyncio.Queue(),
        asyncio.Queue(),
        asyncio.Event(),
    )
    connection.outbound.put_nowait("error")
    entered = asyncio.Event()

    async def sender():
        await connection.outbound.get()
        entered.set()
        try:
            await asyncio.Future()
        finally:
            connection.outbound.task_done()

    connection.sender = asyncio.create_task(sender())
    try:
        await asyncio.wait_for(entered.wait(), 1)
        await asyncio.wait_for(connection._close(), 1)
        assert connection.sender.cancelled() and connection.closed.is_set()
        await asyncio.wait_for(connection.outbound.join(), 1)
        connection.websocket.close.assert_awaited_once_with(code)
        connection.runtime.remove.assert_awaited_once_with(connection)
    finally:
        connection.sender.cancel()
        await asyncio.gather(connection.sender, return_exceptions=True)


@pytest.mark.parametrize("cleanup_failure", [None, OSError, asyncio.CancelledError])
async def test_renew_retries_failed_removal_and_keeps_live_connections(cleanup_failure):
    runtime = SimpleNamespace(
        instance="instance",
        connections={"live": object()},
        settings=SimpleNamespace(instance_lease_seconds=10),
    )
    client = SimpleNamespace(
        eval=AsyncMock(side_effect=OSError("remove")),
        hkeys=AsyncMock(return_value=["removed", "live"]),
    )
    registry = OnlineRegistry(runtime, client, "prefix")
    registry.deadline = time.monotonic() + 10
    with pytest.raises(OSError):
        await registry.remove(SimpleNamespace(client_id="removed"))
    if cleanup_failure is not None:
        client.hkeys.side_effect = cleanup_failure("cleanup")
        with pytest.raises(cleanup_failure):
            await registry.renew()
        client.hkeys.side_effect = None
    client.eval.side_effect, client.eval.return_value = None, 1
    await registry.renew()
    assert client.eval.call_args.args[9:] == ("removed",)
    calls = client.hkeys.await_count
    await registry.renew()
    assert client.hkeys.await_count == calls
    assert client.eval.call_args.args[9:] == ()


async def test_new_removal_failure_during_renew_is_not_forgotten():
    runtime = SimpleNamespace(
        instance="instance", connections={}, settings=SimpleNamespace(instance_lease_seconds=10)
    )
    client = SimpleNamespace(
        eval=AsyncMock(side_effect=[OSError("first"), OSError("second"), 1, 1])
    )
    registry = OnlineRegistry(runtime, client, "prefix")
    registry.deadline = time.monotonic() + 10
    with pytest.raises(OSError):
        await registry.remove(SimpleNamespace(client_id="first"))

    async def snapshot(key):
        with pytest.raises(OSError):
            await registry.remove(SimpleNamespace(client_id="second"))
        return ["first"]

    client.hkeys = AsyncMock(side_effect=snapshot)
    await registry.renew()
    assert client.eval.call_args.args[9:] == ("first",)
    client.hkeys.side_effect, client.hkeys.return_value = None, ["second"]
    await registry.renew()
    assert client.hkeys.await_count == 2
    assert client.eval.call_args.args[9:] == ("second",)

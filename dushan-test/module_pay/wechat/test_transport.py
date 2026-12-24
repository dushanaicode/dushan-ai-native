import asyncio
import json
import logging
import threading
from contextvars import ContextVar, copy_context

import httpx
import pytest

from framework.common.exception import ServiceException
from module_pay.channel.transport import PayTransport
from module_pay.config.pay_settings import PaySettings
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Codes

pytestmark = pytest.mark.unit


class SlowBody(httpx.AsyncByteStream):
    def __init__(self):
        self.started = asyncio.Event()
        self.closed = asyncio.Event()

    async def __aiter__(self):
        self.started.set()
        await asyncio.sleep(10)
        yield b"unexpected"

    async def aclose(self):
        self.closed.set()


async def test_transport_limits_and_shutdown(settings, monkeypatch):
    options = {}
    client = httpx.AsyncClient

    def capture(**kwargs):
        options.update(kwargs)
        return client(**kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", capture)
    transport = PayTransport()
    transport.settings = PaySettings.model_validate(settings)
    await transport.start()
    try:
        assert options["verify"] is True
        assert options["trust_env"] is options["follow_redirects"] is False
        assert options["limits"].max_connections == settings["max_connections"]
        assert transport.client.timeout.as_dict() == {
            "connect": 3,
            "read": 5,
            "write": 5,
            "pool": 2,
        }
        assert await transport.crypto(threading.current_thread) is not threading.current_thread()
    finally:
        await transport.close()
    assert transport.client.is_closed
    assert transport._allow_log not in logging.getLogger("httpx").filters
    assert not any(thread.is_alive() for thread in transport._pool._threads)
    with pytest.raises(ServiceException):
        await transport.crypto(int, "42")


@pytest.mark.parametrize("end", ["cancel", "timeout", "shutdown"])
async def test_cancel_and_timeout_release_stream(wx, monkeypatch, end):
    body = SlowBody()

    async def slow(request):
        return httpx.Response(200, stream=body)

    monkeypatch.setattr(wx.transport.client, "_transport", httpx.MockTransport(slow))
    wx.transport.settings = wx.transport.settings.model_copy(update={"total_timeout_seconds": 0.25})
    task = asyncio.create_task(wx.channel.refund(wx.refund))
    async with asyncio.timeout(2):
        await body.started.wait()
        # 证明网络等待中仍可调度，且用户取消继续传给事务所有者。
        await asyncio.sleep(0.01)
        assert not task.done()
        if end != "timeout":
            if end == "shutdown":
                await wx.transport.close()
                assert wx.transport.client.is_closed
            else:
                task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            pending = await task
            assert pending.result == "UNKNOWN" and pending.failure == "PROVIDER_UNAVAILABLE"
            assert pending.amount_fen is pending.trade_no is pending.channel_refund_no is None
        assert body.closed.is_set() and not wx.transport._requests
        assert not wx.transport._workers and not wx.transport._slots.locked()


async def test_worker_ownership_during_timeout_cancel_and_shutdown(wx):
    shared = wx.transport
    context = ContextVar("database_session")
    token = context.set("SESSION_MARKER")
    started = threading.Event()
    release = threading.Event()

    def slow():
        assert context not in copy_context()
        started.set()
        assert release.wait(3)
        return 1

    async with asyncio.timeout(5):
        task = asyncio.create_task(shared.crypto(slow))
        try:
            while not started.is_set():
                await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert shared._slots.locked() and len(shared._workers) == 1
            shared.settings = shared.settings.model_copy(update={"total_timeout_seconds": 0.05})
            with pytest.raises(ServiceException) as caught:
                await shared.crypto(int, "42")
            assert caught.value.error_code == Codes.PROVIDER_UNAVAILABLE
            assert len(shared._workers) == 1
            shutdown = asyncio.create_task(shared.close())
            await asyncio.sleep(0.01)
            assert not shutdown.done()
            shutdown.cancel()
        finally:
            context.reset(token)
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await shutdown
        assert shared.client.is_closed and not shared._workers and not shared._slots.locked()
        assert not any(thread.is_alive() for thread in shared._pool._threads)


async def test_no_redirect_retry_or_untrusted_text(wx, keys, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    marker = "UPSTREAM_PRIVATE_MARKER"
    calls = []

    def gateway(request):
        calls.append(request.url.host)
        logging.getLogger("httpcore.http11").debug("Wechatpay-Signature %s", marker)
        if len(calls) == 1:
            return httpx.Response(302, headers={"Location": "https://other.example/"}, text=marker)
        if len(calls) == 2:
            return httpx.Response(500, content=json.dumps({"message": marker}).encode())
        if len(calls) == 3:
            return httpx.Response(200, content=b"x" * (wx.transport.settings.max_body_bytes + 1))
        raise httpx.ReadTimeout(marker, request=request)

    monkeypatch.setattr(wx.transport.client, "_transport", httpx.MockTransport(gateway))
    for _ in range(4):
        result = await wx.channel.submit(wx.payment)
        assert result.fact.result == "UNKNOWN" and result.payment_action.action == "NONE"
        assert result.fact.amount_fen is None and result.fact.verified == frozenset()
        assert marker not in repr(result) + result.model_dump_json()
    assert calls == ["api.mch.weixin.qq.com"] * 4
    with pytest.raises(ServiceException) as caught:
        await wx.transport.send(
            httpx.Request("GET", "https://api.mch.weixin.qq.com/v3/pay/transactions/native")
        )
    assert caught.value.__context__ is caught.value.__cause__ is None
    logging.getLogger("httpx").info("outside-payment")
    assert "outside-payment" in caplog.text
    diagnostics = caplog.text + str(caught.value) + repr(wx.transport.settings)
    for sensitive in (
        marker,
        keys.api,
        "PRIVATE KEY",
        "PUBLIC KEY",
        "signature=",
        "Wechatpay-Signature",
    ):
        assert sensitive not in diagnostics

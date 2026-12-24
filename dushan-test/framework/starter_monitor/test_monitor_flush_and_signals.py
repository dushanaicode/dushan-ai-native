import asyncio
import threading
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from loguru import logger
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

from framework.starter_monitor.core.bounded_span_exporter import BoundedSpanExporter
from framework.starter_monitor.core.monitor_diagnostics import MonitorDiagnostics
from framework.starter_monitor.core.monitor_service import MonitorService
from framework.starter_monitor.core.monitor_span import MonitorSpan
from framework.starter_monitor.core.monitor_span_processor import MonitorSpanProcessor
from framework.starter_monitor.utils.trace_utils import TraceUtils


class _ControlSignal(BaseException):
    pass


class _SlowBlockingExporter(SpanExporter):
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()

    def export(self, spans):
        self.started.set()
        self.release.wait(5)
        return SpanExportResult.SUCCESS

    def shutdown(self):
        self.release.set()


def test_processor_force_flush_respects_sdk_false_return(settings):
    diagnostics = MonitorDiagnostics()
    exporter = BoundedSpanExporter(
        SimpleNamespace(export=lambda spans: SpanExportResult.SUCCESS, shutdown=lambda: None),
        0.1,
        diagnostics,
    )
    processor = MonitorSpanProcessor(exporter, settings())
    try:
        processor._batch.force_flush = Mock(return_value=False)
        assert processor.force_flush(500) is False
    finally:
        processor.shutdown()


async def test_slow_flush_times_out_promptly_without_blocking_on_end(settings):
    slow = _SlowBlockingExporter()
    service = MonitorService(
        settings(
            export_timeout_seconds=0.05,
            flush_timeout_seconds=0.1,
            shutdown_timeout_seconds=0.1,
            schedule_delay_millis=60000,
        )
    )
    await service.open(diagnostic_logger=logger, exporter=slow)
    try:
        with service.span("slow-root"):
            pass
        start = monotonic()
        flush_task = asyncio.create_task(service.flush())
        assert await asyncio.to_thread(slow.started.wait, 2.0)

        # Ending a concurrent span while flush is blocked on the slow exporter must not stall.
        span_start = monotonic()
        with service.span("concurrent-request"):
            pass
        assert monotonic() - span_start < 0.08

        result = await asyncio.wait_for(flush_task, timeout=1.0)
        elapsed = monotonic() - start
        assert result is False
        assert elapsed < 0.6
        assert service.get_statistics()["flush_failures"] >= 1
    finally:
        slow.release.set()
        await asyncio.wait_for(service.close(), timeout=3.0)


async def test_monitor_flush_propagates_internal_cancellation_and_close_recovers(settings):
    slow = _SlowBlockingExporter()
    service = MonitorService(
        settings(
            export_timeout_seconds=0.05,
            flush_timeout_seconds=1.0,
            shutdown_timeout_seconds=0.2,
            schedule_delay_millis=60000,
        )
    )
    await service.open(diagnostic_logger=logger, exporter=slow)
    try:
        with service.span("cancel-flush-span"):
            pass
        caller = asyncio.create_task(service.flush())
        assert await asyncio.to_thread(slow.started.wait, 2.0)
        internal_task = service._flush_task
        assert internal_task is not None
        internal_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(caller, timeout=1.0)
        assert internal_task.cancelled()
    finally:
        slow.release.set()
        await asyncio.wait_for(service.close(), timeout=3.0)
    assert service.get_statistics()["state"] == "closed"


def test_bounded_exporter_releases_quota_and_propagates_control_signal():
    class SignalExporter(SpanExporter):
        def export(self, spans):
            raise _ControlSignal("stop")

        def shutdown(self):
            pass

    diagnostics = MonitorDiagnostics()
    bounded = BoundedSpanExporter(SignalExporter(), 0.1, diagnostics)
    assert bounded.reserve(4) is True
    assert bounded.pending == 1
    with pytest.raises(_ControlSignal):
        bounded.export([object()])
    assert bounded.pending == 0


def test_monitor_diagnostics_counts_log_failures_and_propagates_control_signal():
    diagnostics = MonitorDiagnostics()
    diagnostics.logger = SimpleNamespace(warning=Mock(side_effect=RuntimeError("logger broken")))
    diagnostics.increment("export_failures", warn=True)
    assert diagnostics.snapshot()["diagnostic_log_failures"] == 1

    diagnostics.logger = SimpleNamespace(warning=Mock(side_effect=_ControlSignal("exit")))
    with pytest.raises(_ControlSignal):
        diagnostics.increment("processor_failures", warn=True)


def test_processor_on_end_releases_quota_and_propagates_control_signal(settings):
    diagnostics = MonitorDiagnostics()
    bounded = BoundedSpanExporter(
        SimpleNamespace(export=lambda spans: SpanExportResult.SUCCESS, shutdown=lambda: None),
        0.1,
        diagnostics,
    )
    processor = MonitorSpanProcessor(bounded, settings())
    try:
        processor._batch.on_end = Mock(side_effect=_ControlSignal("exit"))
        sampled_span = SimpleNamespace(
            context=SimpleNamespace(trace_flags=SimpleNamespace(sampled=True))
        )
        with pytest.raises(_ControlSignal):
            processor.on_end(sampled_span)
        assert bounded.pending == 0
    finally:
        processor.shutdown()


async def test_monitor_service_span_and_trace_utils_propagate_control_signals(settings):
    service = MonitorService(settings(exporter="none"))
    await service.open(diagnostic_logger=logger)
    try:
        with pytest.raises(_ControlSignal):
            service._observe(Mock(side_effect=_ControlSignal("exit")))

        service._tracer = SimpleNamespace(start_span=Mock(side_effect=_ControlSignal("exit")))
        with pytest.raises(_ControlSignal):
            with service.span("boom"):
                pass

        bad_raw = SimpleNamespace(
            is_recording=Mock(return_value=True),
            set_status=Mock(side_effect=_ControlSignal("exit")),
            add_event=Mock(side_effect=_ControlSignal("exit")),
            end=Mock(),
        )
        wrapped = MonitorSpan(bad_raw, service.policy, service.diagnostics, lambda _: None)
        with pytest.raises(_ControlSignal):
            wrapped.set_status("ERROR")
        with pytest.raises(_ControlSignal):
            wrapped.record_exception(RuntimeError("x"))

        with pytest.raises(_ControlSignal):
            TraceUtils.on_error(RuntimeError("x"), span=wrapped)
    finally:
        await asyncio.wait_for(service.close(), timeout=3.0)


def test_processor_concurrent_force_flush_does_not_resume_mid_drain(settings):
    diagnostics = MonitorDiagnostics()
    exporter = BoundedSpanExporter(
        SimpleNamespace(export=lambda spans: SpanExportResult.SUCCESS, shutdown=lambda: None),
        0.1,
        diagnostics,
    )
    processor = MonitorSpanProcessor(exporter, settings())
    first_entered = threading.Event()
    first_release = threading.Event()
    active = 0
    max_active = 0
    guard = threading.Lock()

    def serialized_batch_flush(timeout_millis):
        nonlocal active, max_active
        with guard:
            active += 1
            max_active = max(max_active, active)
            first_call = max_active == 1 and not first_entered.is_set()
        if first_call:
            first_entered.set()
            first_release.wait(2.0)
        with guard:
            active -= 1
        return True

    processor._batch.force_flush = serialized_batch_flush
    results: list[bool] = []
    t1 = threading.Thread(target=lambda: results.append(processor.force_flush(500)))
    t2 = threading.Thread(target=lambda: results.append(processor.force_flush(500)))
    try:
        t1.start()
        assert first_entered.wait(2.0)
        t2.start()
        # Give second thread a moment to reach force_flush while first holds _flush_lock.
        threading.Event().wait(0.05)
        first_release.set()
        t1.join(timeout=2.0)
        t2.join(timeout=2.0)
        assert not t1.is_alive() and not t2.is_alive()
        assert max_active == 1
        assert results == [True, True]
    finally:
        first_release.set()
        processor.shutdown()


async def test_timed_out_flush_future_exception_is_retrieved_without_loop_error(settings):
    import gc

    entered = threading.Event()
    release = threading.Event()

    class SlowExplodingExporter(SpanExporter):
        def export(self, spans):
            entered.set()
            release.wait(2.0)
            return SpanExportResult.SUCCESS

        def shutdown(self):
            release.set()

    loop = asyncio.get_running_loop()
    loop_errors: list[dict] = []
    previous_handler = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, context: loop_errors.append(context))
    service = MonitorService(
        settings(
            export_timeout_seconds=0.05,
            flush_timeout_seconds=0.1,
            shutdown_timeout_seconds=0.1,
            schedule_delay_millis=60000,
        )
    )
    await service.open(diagnostic_logger=logger, exporter=SlowExplodingExporter())
    try:

        def exploding_flush(timeout_millis):
            entered.set()
            release.wait(2.0)
            raise RuntimeError("late flush failure")

        service._processor.force_flush = exploding_flush
        assert await asyncio.wait_for(service.flush(), timeout=1.0) is False
        assert await asyncio.to_thread(entered.wait, 2.0)
        release.set()
        # Wait for the late future to settle without awaiting it, then drop reference and GC.
        future = service._flush_future
        assert future is not None
        deadline = loop.time() + 2.0
        while not future.done():
            assert loop.time() < deadline
            await asyncio.sleep(0.01)
        service._flush_future = None
        del future
        gc.collect()
        await asyncio.sleep(0)
        assert not [err for err in loop_errors if "never retrieved" in err.get("message", "")]
    finally:
        release.set()
        loop.set_exception_handler(previous_handler)
        await asyncio.wait_for(service.close(), timeout=3.0)

import asyncio
import base64
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import BaseModel

from framework.starter_cache.core.cache_key_registry import CacheKeyRegistry
from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.after_commit_exception import AfterCommitException
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_mq.core.consumer_invoker import ConsumerInvoker
from framework.starter_mq.core.consumer_runner import ConsumerRunner
from framework.starter_mq.core.message_codec import MessageCodec
from framework.starter_mq.core.mq_service import MQService
from framework.starter_mq.core.outbox_service import OutboxService
from framework.starter_mq.definitions.constants.mq_error_codes import MQErrorCodes
from framework.starter_mq.definitions.enums.exhausted_policy import ExhaustedPolicy
from framework.starter_mq.definitions.enums.message_mode import MessageMode
from framework.starter_mq.definitions.enums.message_state import MessageState
from framework.starter_mq.definitions.enums.mq_backend import MQBackend
from framework.starter_mq.definitions.enums.outbox_state import OutboxState
from framework.starter_mq.exception.message_not_accepted import MessageNotAccepted
from framework.starter_mq.exception.message_rejected import MessageRejected
from framework.starter_mq.exception.message_result_unknown import MessageResultUnknown
from framework.starter_mq.exception.mq_exception import MQException
from framework.starter_mq.model.consumer_definition import ConsumerDefinition
from framework.starter_mq.model.message_context import MessageContext
from framework.starter_mq.model.message_envelope import MessageEnvelope
from framework.starter_mq.model.outbox_record import OutboxRecord
from framework.starter_mq.model.prepared_message import PreparedMessage
from framework.starter_mq.model.publish_command import PublishCommand
from framework.starter_mq.model.retry_policy import RetryPolicy
from framework.starter_mq.starter.mq_starter import MQStarter
from framework.starter_security.definitions.constants.security_error_codes import SecurityErrorCodes
from framework.starter_security.exception.security_exception import SecurityException
from starter_mq.test_declarations import settings as mq_settings

pytestmark = pytest.mark.unit


class _Payload(BaseModel):
    value: int


class _FalsyError(RuntimeError):
    def __bool__(self) -> bool:
        return False


class _Span:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def set_status(self, status):
        pass


class _MemoryReplay:
    def __init__(self, initial=None):
        self.records = {} if initial is None else dict(initial)
        self.writes = []
        self.lock_obj = None

    def key(self, definition, envelope, *, instance):
        return f"replay:{definition.key}:{envelope.message_id}"

    def lock(self, key):
        return self.lock_obj

    async def read(self, key):
        return self.records.get(key)

    async def write(self, key, lock, values):
        copied = dict(values)
        self.records[key] = copied
        self.writes.append(copied)


def _make_definition(**changes):
    base = ConsumerDefinition(
        key="orders",
        destination="events",
        mode=MessageMode.STREAM,
        message=_Payload,
        group="workers",
        retry=RetryPolicy(count=2, delay_seconds=1.0, backoff=2.0, max_delay_seconds=4.0),
        exhausted=ExhaustedPolicy.DEAD_LETTER,
        session_policy=None,
        workload_capabilities=frozenset({"mq:test"}),
    )
    return replace(base, **changes)


def _make_envelope(codec, definition, *, value=1, attempt=0):
    now = time.time()
    payload = _Payload(value=value).model_dump_json().encode()
    raw = MessageEnvelope(
        version=1,
        message_id="a" * 32,
        destination=definition.destination,
        authority="workload",
        capability="mq:test",
        proof=base64.b64encode(b"proof").decode(),
        payload=base64.b64encode(payload).decode(),
        issued_at=now - 1,
        expires_at=now + 60,
        attempt=attempt,
        ready_at=now - 1,
        consumer_key=definition.key if attempt > 0 else None,
        trace_headers={},
        signature="0" * 64,
    )
    return codec.sign(raw)


def _make_lock(*, release_error=None):
    return SimpleNamespace(
        is_valid=True,
        release_required=True,
        acquire=AsyncMock(return_value=True),
        renew=AsyncMock(return_value=True),
        release=AsyncMock(side_effect=release_error),
    )


def _make_delivery(body):
    return SimpleNamespace(
        body=body,
        retry=False,
        acknowledge=AsyncMock(),
        release=AsyncMock(),
    )


def _make_runtime(
    handler_instance,
    *,
    interceptors=(),
    replay=None,
    lock=None,
    security_run=None,
):
    cfg = mq_settings(
        enabled=True,
        signing_secret="test-only-signing-secret-0123456789",
        renew_seconds=0.5,
        lease_seconds=5.0,
        command_timeout_seconds=1.0,
        handler_timeout_seconds=5.0,
    )
    codec = MessageCodec(cfg)
    replay_store = _MemoryReplay() if replay is None else replay
    replay_store.lock_obj = _make_lock() if lock is None else lock
    recorded = []
    dead_letters = []
    retries = []

    async def default_run_workload_message(
        proof, payload, callback, *args, audience, capability, domain=None, **kwargs
    ):
        return await callback(payload, *args, **kwargs)

    security = SimpleNamespace(
        context=SimpleNamespace(current=lambda: None, current_workload=lambda: object()),
        run_workload_message=AsyncMock(
            side_effect=default_run_workload_message if security_run is None else security_run
        ),
        run_message=AsyncMock(),
    )
    instances = {type(handler_instance): handler_instance}
    interceptor_types = []
    for index, interceptor in enumerate(interceptors):
        cls = type(f"Interceptor{index}", (), {"__mq_interceptor__": index})
        instances[cls] = interceptor
        interceptor_types.append(cls)

    async def run_isolated(fn):
        return await fn()

    async def append_record(record):
        recorded.append(record)

    async def call_op(awaitable):
        return await awaitable

    async def save_dlq(definition, body):
        dead_letters.append((definition, body))

    async def save_retry(definition, envelope, body):
        retries.append((definition, envelope, body))

    runtime = SimpleNamespace(
        settings=cfg,
        codec=codec,
        replay=replay_store,
        instance="inst-1",
        security=security,
        application=SimpleNamespace(
            container=SimpleNamespace(get=lambda key: instances[key]),
            tasks=SimpleNamespace(run_isolated=run_isolated),
        ),
        monitor=SimpleNamespace(
            span=lambda *args, **kwargs: _Span(),
            extract=lambda headers: None,
        ),
        backend=SimpleNamespace(
            dead_letter=AsyncMock(side_effect=save_dlq), retry=AsyncMock(side_effect=save_retry)
        ),
        interceptors=tuple(interceptor_types),
        records=SimpleNamespace(append=append_record),
        call=call_op,
        cancelling=0,
        completed=0,
        duplicates=0,
        rejected=0,
        observation_failures=0,
    )
    return runtime, recorded, dead_letters, retries


def _irreversible_errors():
    unknown_db = DatabaseException(DatabaseErrorCodes.CONNECTION_FAILED).set_outcome(
        TransactionOutcome.UNKNOWN
    )
    committed_db = DatabaseException(DatabaseErrorCodes.CONNECTION_FAILED).set_outcome(
        TransactionOutcome.COMMITTED
    )
    after_commit = AfterCommitException(cause=RuntimeError("after commit failed"))
    wrapped = RuntimeError("outer wrapper")
    wrapped.__cause__ = unknown_db
    grouped = BaseExceptionGroup("group", [RuntimeError("other"), unknown_db])
    return [unknown_db, committed_db, after_commit, wrapped, grouped]


@pytest.mark.parametrize("error", _irreversible_errors())
async def test_irreversible_database_outcomes_settle_unknown_without_retry(error):
    definition = _make_definition()

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            raise error

    runtime, recorded, dead_letters, retries = _make_runtime(Handler())
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    status = await runner.run(Handler, delivery)

    assert status == "settled"
    assert not retries
    assert len(dead_letters) == 1
    assert len(recorded) == 1
    assert recorded[0].state is MessageState.UNKNOWN
    import json

    dlq_payload = json.loads(dead_letters[0][1])
    assert dlq_payload["state"] == "unknown"
    assert dlq_payload["replayable"] is False
    assert dlq_payload["envelope"] is None


@pytest.mark.parametrize(
    "outcome", [TransactionOutcome.ROLLED_BACK, TransactionOutcome.NOT_EXECUTED]
)
async def test_rolled_back_and_not_executed_database_errors_still_retry(outcome):
    definition = _make_definition()

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            error = DatabaseException(DatabaseErrorCodes.DEADLOCK).set_outcome(outcome)
            error.retryable = True
            raise error

    runtime, recorded, dead_letters, retries = _make_runtime(Handler())
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    status = await runner.run(Handler, delivery)

    assert status == "settled"
    assert not dead_letters
    assert len(retries) == 1
    assert recorded[0].state is MessageState.RETRY


async def test_mid_handler_cancellation_settles_unknown_and_never_reverts_ready():
    definition = _make_definition()
    entered = asyncio.Event()

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            entered.set()
            await asyncio.Future()

    runtime, recorded, dead_letters, retries = _make_runtime(Handler())
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    task = asyncio.create_task(runner.run(Handler, delivery))
    await asyncio.wait_for(entered.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert all(entry.get("stage") != "ready" for entry in runtime.replay.writes)
    assert not retries
    assert len(dead_letters) == 1
    assert recorded[0].state is MessageState.UNKNOWN
    delivery.acknowledge.assert_awaited_once()
    delivery.release.assert_not_awaited()


async def test_pre_handler_cancellation_reverts_ready_and_releases_delivery():
    definition = _make_definition()
    in_auth = asyncio.Event()
    called = []

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            called.append(True)

    async def slow_auth(*args, **kwargs):
        in_auth.set()
        await asyncio.Future()

    runtime, recorded, dead_letters, retries = _make_runtime(Handler(), security_run=slow_auth)
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    task = asyncio.create_task(runner.run(Handler, delivery))
    await asyncio.wait_for(in_auth.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert not called
    assert runtime.replay.writes[-1]["stage"] == "ready"
    assert not dead_letters and not retries
    delivery.release.assert_awaited_once()
    delivery.acknowledge.assert_not_awaited()


async def test_interruption_after_business_succeeded_preserves_succeeded_and_propagates():
    definition = _make_definition()
    post_business = asyncio.Event()

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            return None

    async def slow_security_exit(
        proof, payload, callback, *args, audience, capability, domain=None, **kwargs
    ):
        result = await callback(payload, *args, **kwargs)
        post_business.set()
        await asyncio.Future()
        return result

    runtime, recorded, dead_letters, retries = _make_runtime(
        Handler(), security_run=slow_security_exit
    )
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    task = asyncio.create_task(runner.run(Handler, delivery))
    await asyncio.wait_for(post_business.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert recorded[0].state is MessageState.SUCCEEDED
    assert not dead_letters and not retries
    assert runtime.replay.writes[-1]["stage"] == "done"
    delivery.acknowledge.assert_awaited_once()


@pytest.mark.parametrize(
    "auth_error",
    [
        SecurityException(SecurityErrorCodes.CONFIGURATION),
        RuntimeError("unexpected auth boundary failure"),
    ],
)
async def test_auth_configuration_and_unclassified_errors_halt_instead_of_retrying(auth_error):
    definition = _make_definition()

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            pytest.fail("handler must not execute")

    async def failing_auth(*args, **kwargs):
        raise auth_error

    runtime, recorded, dead_letters, retries = _make_runtime(Handler(), security_run=failing_auth)
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    status = await runner.run(Handler, delivery)

    assert status == "halt"
    assert not retries and not dead_letters
    assert runtime.replay.writes[-1]["stage"] == "ready"
    delivery.release.assert_awaited_once()
    delivery.acknowledge.assert_not_awaited()


async def test_auth_transient_unavailability_retries_without_halting():
    definition = _make_definition()

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            pytest.fail("handler must not execute")

    async def unavailable_auth(*args, **kwargs):
        raise SecurityException(SecurityErrorCodes.UNAVAILABLE)

    runtime, recorded, dead_letters, retries = _make_runtime(
        Handler(), security_run=unavailable_auth
    )
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    status = await runner.run(Handler, delivery)

    assert status == "settled"
    assert len(retries) == 1
    assert recorded[0].state is MessageState.RETRY


async def test_workload_consumer_passes_declared_domain_to_security_and_validates_at_startup():
    definition = _make_definition(workload_domain="member")

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            return None

    runtime, recorded, _, _ = _make_runtime(Handler())
    envelope = _make_envelope(runtime.codec, definition)
    context = MessageContext(envelope.message_id, definition.key, definition.destination, 0)
    invoker = ConsumerInvoker(runtime)

    outcome = await invoker.invoke(
        Handler, envelope, context, asyncio.Event(), runtime.replay.lock_obj
    )

    assert outcome.state is MessageState.SUCCEEDED
    assert runtime.security.run_workload_message.await_args.kwargs["domain"] == "member"

    # MQStarter.open 必须在启动期校验消费声明的 workload_domain
    from framework.starter_di.definitions.enums.binding_outcome_enum import BindingOutcomeEnum
    from framework.starter_mq.core.mq_service import MQService
    from framework.starter_security.spi.message_security_provider import MessageSecurityProvider

    bad_definition = _make_definition(workload_domain="ghost")

    class BadHandler:
        __mq_consumer__ = bad_definition

    cache_keys = CacheKeyRegistry()
    cfg = mq_settings(enabled=True, signing_secret="test-only-signing-secret-0123456789")
    from fixtures.cache_fixtures import cache_settings

    cache_keys.register([], cache_settings(), resource_keys=[cfg.cache_key()])

    def validate_policy(policy):
        if policy.domain == "ghost":
            raise SecurityException(SecurityErrorCodes.CONFIGURATION)

    values = {
        MessageSecurityProvider: object(),
        CacheKeyRegistry: cache_keys,
    }
    container = SimpleNamespace(
        get_binding_diagnostics=lambda: [
            SimpleNamespace(
                component=f"{BadHandler.__module__}.{BadHandler.__qualname__}",
                outcome=BindingOutcomeEnum.SELECTED,
            )
        ],
        get_optional=lambda key: values.get(key),
    )
    starter = MQStarter(cfg, SimpleNamespace(container=container), MQService())
    with pytest.raises(SecurityException) as caught:
        await starter.open(
            components=[BadHandler],
            cache=object(),
            security=SimpleNamespace(validate_policy=validate_policy),
            database=None,
            job=None,
        )
    assert caught.value.error_code is SecurityErrorCodes.CONFIGURATION


@pytest.mark.parametrize("handler_error", [None, MQException(MQErrorCodes.CAPACITY)])
@pytest.mark.parametrize(
    "exit_error",
    [
        MessageResultUnknown("commit outcome lost"),
        DatabaseException(DatabaseErrorCodes.CONNECTION_FAILED).set_outcome(
            TransactionOutcome.UNKNOWN
        ),
    ],
)
async def test_interceptor_exit_unknown_escalates_settlement_after_running_all_interceptors(
    handler_error, exit_error
):
    definition = _make_definition()
    exits = []

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            if handler_error is not None:
                raise handler_error

    class OuterInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            try:
                yield
            finally:
                exits.append("outer")

    class InnerInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            try:
                yield
            finally:
                exits.append("inner")
                raise exit_error

    runtime, recorded, dead_letters, retries = _make_runtime(
        Handler(), interceptors=(OuterInterceptor(), InnerInterceptor())
    )
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    status = await runner.run(Handler, delivery)

    assert status == "settled"
    assert exits == ["inner", "outer"]
    assert not retries
    assert len(dead_letters) == 1
    assert recorded[0].state is MessageState.UNKNOWN


async def test_interceptor_exit_cancellation_runs_remaining_interceptors_and_propagates_after_settlement():
    definition = _make_definition()
    exits = []

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            return None

    class OuterInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            try:
                yield
            finally:
                exits.append("outer")

    class InnerInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            try:
                yield
            finally:
                exits.append("inner")
                raise asyncio.CancelledError()

    runtime, recorded, dead_letters, retries = _make_runtime(
        Handler(), interceptors=(OuterInterceptor(), InnerInterceptor())
    )
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    with pytest.raises(asyncio.CancelledError):
        await runner.run(Handler, delivery)

    assert exits == ["inner", "outer"]
    assert recorded[0].state is MessageState.SUCCEEDED
    assert not dead_letters and not retries
    delivery.acknowledge.assert_awaited_once()


@pytest.mark.parametrize("exit_failure", [RuntimeError("cleanup"), SystemExit(2)])
async def test_security_exit_preserves_succeeded_and_propagates_exit_signal_after_settlement(
    exit_failure,
):
    definition = _make_definition()

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            return None

    async def failing_security_exit(
        proof, payload, callback, *args, audience, capability, domain=None, **kwargs
    ):
        await callback(payload, *args, **kwargs)
        raise exit_failure

    runtime, recorded, dead_letters, retries = _make_runtime(
        Handler(), security_run=failing_security_exit
    )
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    if isinstance(exit_failure, SystemExit):
        with pytest.raises(SystemExit):
            await runner.run(Handler, delivery)
    else:
        assert await runner.run(Handler, delivery) == "settled"
        assert "RuntimeError" in recorded[0].observation_error_types

    assert recorded[0].state is MessageState.SUCCEEDED
    assert not dead_letters and not retries
    delivery.acknowledge.assert_awaited_once()


async def test_falsy_exception_preserves_type_and_traceback_in_invoker_runner_and_outbox():
    definition = _make_definition(
        retry=RetryPolicy(count=0, delay_seconds=1.0, backoff=2.0, max_delay_seconds=4.0)
    )
    seen = []

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            raise _FalsyError("falsy failure")

    class Inspector:
        def enter(self, context):
            class _Manager:
                async def __aenter__(self):
                    return None

                async def __aexit__(self, exc_type, exc, tb):
                    seen.append((exc_type, exc, tb is not None))
                    return False

            return _Manager()

    runtime, recorded, dead_letters, _ = _make_runtime(Handler(), interceptors=(Inspector(),))
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    await runner.run(Handler, delivery)

    assert len(seen) == 1
    assert seen[0][0] is _FalsyError
    assert isinstance(seen[0][1], _FalsyError)
    assert seen[0][2] is True
    assert recorded[0].error_type == "_FalsyError"
    import json

    payload = json.loads(dead_letters[0][1])
    assert payload["error_type"] == "_FalsyError"
    assert payload["state"] == "unknown"
    assert payload["replayable"] is False
    assert payload["envelope"] is None

    # OutboxService.dispatch 遇到假值异常时也必须持久化其异常类型名
    from datetime import UTC, datetime, timedelta

    finished = []
    record = OutboxRecord(
        id="0" * 64,
        message=PreparedMessage(mode=MessageMode.STREAM, envelope=envelope),
        state=OutboxState.SENDING,
        attempts=1,
        created_at=datetime.now(UTC),
        ready_at=datetime.now(UTC),
        claim_token="token",
        claim_expires_at=datetime.now(UTC) + timedelta(seconds=30),
        finished_at=None,
        error_type=None,
    )

    async def claim(**kwargs):
        return record

    async def finish(item, **kwargs):
        finished.append(kwargs)

    outbox_runtime = SimpleNamespace(
        settings=mq_settings(
            enabled=True,
            outbox_enabled=True,
            signing_secret="test-only-signing-secret-0123456789",
        ),
        outbox=SimpleNamespace(claim=claim, finish=finish),
        database=object(),
        call=lambda op: op,
    )
    mq_service = SimpleNamespace(
        require_runtime=lambda: outbox_runtime,
        send_prepared=AsyncMock(side_effect=_FalsyError("outbox falsy")),
    )
    outbox_service = OutboxService(mq_service)
    await outbox_service.dispatch(limit=1)
    assert finished[0]["state"] is OutboxState.UNKNOWN
    assert finished[0]["error_type"] == "_FalsyError"


async def test_lock_release_failure_on_duplicate_early_return_counts_observation_failure():
    definition = _make_definition()

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            pytest.fail("duplicate message must not execute")

    runtime, recorded, _, _ = _make_runtime(
        Handler(), lock=_make_lock(release_error=OSError("release failed"))
    )
    envelope = _make_envelope(runtime.codec, definition)
    key = runtime.replay.key(definition, envelope, instance=None)
    runtime.replay.records[key] = {
        "digest": runtime.codec.digest(envelope),
        "stage": "done",
        "attempt": 0,
    }
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    status = await runner.run(Handler, delivery)

    assert status == "settled"
    assert not recorded
    assert runtime.duplicates == 1
    assert runtime.observation_failures == 1


@pytest.mark.parametrize(
    ("backend", "mode", "destination"),
    [
        (MQBackend.RABBITMQ, MessageMode.QUEUE, "dlq.orders"),
        (MQBackend.RABBITMQ, MessageMode.QUEUE, "retry.orders"),
        (MQBackend.KAFKA, MessageMode.TOPIC, "dlq:orders"),
        (MQBackend.KAFKA, MessageMode.TOPIC, "retry:orders"),
    ],
)
async def test_mq_service_rejects_reserved_backend_destinations(backend, mode, destination):
    service = MQService()
    cfg = mq_settings(
        enabled=True,
        backend=backend.value,
        signing_secret="test-only-signing-secret-0123456789",
        rabbit_url="amqp://guest:guest@127.0.0.1:5672/" if backend is MQBackend.RABBITMQ else None,
        kafka_bootstrap_servers=("127.0.0.1:9092",) if backend is MQBackend.KAFKA else (),
    )
    service.runtime = SimpleNamespace(phase="ready", settings=cfg)
    with pytest.raises(MQException) as caught:
        await service.prepare(
            PublishCommand(destination=destination, mode=mode, message=_Payload(value=1))
        )
    assert caught.value.error_code is MQErrorCodes.DECLARATION


async def test_mq_starter_rejects_unregistered_cache_key():
    from fixtures.cache_fixtures import cache_settings
    from framework.starter_security.spi.message_security_provider import MessageSecurityProvider

    cache_keys = CacheKeyRegistry()
    cache_keys.register([], cache_settings())
    cfg = mq_settings(enabled=True, signing_secret="test-only-signing-secret-0123456789")
    values = {
        MessageSecurityProvider: object(),
        CacheKeyRegistry: cache_keys,
    }
    container = SimpleNamespace(
        get_binding_diagnostics=lambda: [],
        get_optional=lambda key: values.get(key),
    )
    starter = MQStarter(cfg, SimpleNamespace(container=container), MQService())
    with pytest.raises(MQException) as caught:
        await starter.open(
            components=[],
            cache=object(),
            security=SimpleNamespace(validate_policy=lambda policy: None),
            database=None,
            job=None,
        )
    assert caught.value.error_code is MQErrorCodes.CONFIGURATION


async def test_mq_starter_rejects_missing_cache_key_registry():
    from framework.starter_security.spi.message_security_provider import MessageSecurityProvider

    cfg = mq_settings(enabled=True, signing_secret="test-only-signing-secret-0123456789")
    values = {MessageSecurityProvider: object()}
    container = SimpleNamespace(
        get_binding_diagnostics=lambda: [],
        get_optional=lambda key: values.get(key),
    )
    starter = MQStarter(cfg, SimpleNamespace(container=container), MQService())
    with pytest.raises(MQException) as caught:
        await starter.open(
            components=[],
            cache=object(),
            security=SimpleNamespace(validate_policy=lambda policy: None),
            database=None,
            job=None,
        )
    assert caught.value.error_code is MQErrorCodes.CONFIGURATION


async def test_timeout_with_hold_policy_returns_halt_records_timeout_and_pauses_runtime():
    from framework.starter_mq.core.mq_runtime import MQRuntime

    definition = _make_definition(
        retry=RetryPolicy(count=0, delay_seconds=1.0, backoff=2.0, max_delay_seconds=4.0),
        exhausted=ExhaustedPolicy.HOLD,
    )

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            await asyncio.Future()

    runtime, recorded, dead_letters, retries = _make_runtime(Handler())
    runtime.settings = runtime.settings.model_copy(update={"handler_timeout_seconds": 0.03})
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    status = await runner.run(Handler, delivery)

    assert status == "halt"
    assert not dead_letters and not retries
    assert len(recorded) == 1
    assert recorded[0].state is MessageState.UNKNOWN
    assert recorded[0].error_type == "TimeoutError"

    # 同步验证 MQRuntime._process 收到 halt 后正确暂停消费者并取消 actor。
    runtime2, recorded2, _, _ = _make_runtime(Handler())
    runtime2.settings = runtime2.settings.model_copy(update={"handler_timeout_seconds": 0.03})
    actor = asyncio.create_task(asyncio.Event().wait())
    runtime2.runner = ConsumerRunner(runtime2)
    runtime2.paused = set()
    runtime2.actors = {definition.key: actor}
    runtime2.background_error_types = []
    delivery2 = _make_delivery(runtime2.codec.encode(_make_envelope(runtime2.codec, definition)))
    try:
        await MQRuntime._process(runtime2, Handler, delivery2, asyncio.Semaphore(1))
        await asyncio.gather(actor, return_exceptions=True)
        assert definition.key in runtime2.paused
        assert actor.cancelled()
        assert recorded2[0].state is MessageState.UNKNOWN
        assert recorded2[0].error_type == "TimeoutError"
    finally:
        actor.cancel()
        await asyncio.gather(actor, return_exceptions=True)


async def test_lease_loss_with_hold_policy_returns_unknown_and_pauses_runtime():
    from framework.starter_mq.core.mq_runtime import MQRuntime

    definition = _make_definition(
        retry=RetryPolicy(count=0, delay_seconds=1.0, backoff=2.0, max_delay_seconds=4.0),
        exhausted=ExhaustedPolicy.HOLD,
    )
    entered = asyncio.Event()

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            entered.set()
            await asyncio.Future()

    runtime, _, _, _ = _make_runtime(Handler())
    envelope = _make_envelope(runtime.codec, definition)
    context = MessageContext(envelope.message_id, definition.key, definition.destination, 0)
    lease_lost = asyncio.Event()
    invoker = ConsumerInvoker(runtime)

    async def trigger_loss():
        await asyncio.wait_for(entered.wait(), 1)
        lease_lost.set()

    trigger = asyncio.create_task(trigger_loss())
    outcome = await invoker.invoke(Handler, envelope, context, lease_lost, runtime.replay.lock_obj)
    await trigger

    assert outcome.state is MessageState.UNKNOWN
    assert isinstance(outcome.error, MQException)
    assert outcome.error.error_code is MQErrorCodes.LEASE

    # 验证在 MQRuntime._process 下丢租约触发 HOLD 暂停消费（模拟续租返回 False）。
    entered.clear()
    lock = _make_lock()
    lock.renew = AsyncMock(return_value=False)
    runtime2, recorded2, _, _ = _make_runtime(Handler(), lock=lock)
    runtime2.settings = runtime2.settings.model_copy(update={"renew_seconds": 0.02})
    actor = asyncio.create_task(asyncio.Event().wait())
    runtime2.runner = ConsumerRunner(runtime2)
    runtime2.paused = set()
    runtime2.actors = {definition.key: actor}
    runtime2.background_error_types = []
    delivery2 = _make_delivery(runtime2.codec.encode(_make_envelope(runtime2.codec, definition)))
    try:
        await MQRuntime._process(runtime2, Handler, delivery2, asyncio.Semaphore(1))
        await asyncio.gather(actor, return_exceptions=True)
        assert definition.key in runtime2.paused
        assert actor.cancelled()
        assert recorded2[0].state is MessageState.UNKNOWN
        assert recorded2[0].error_type == "MQException"
    finally:
        actor.cancel()
        await asyncio.gather(actor, return_exceptions=True)


async def test_external_cancel_during_timeout_cleanup_settles_and_propagates():
    definition = _make_definition(
        retry=RetryPolicy(count=0, delay_seconds=1.0, backoff=2.0, max_delay_seconds=4.0),
    )
    cancelling_entered = asyncio.Event()
    release_cleanup = asyncio.Event()

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                cancelling_entered.set()
                await release_cleanup.wait()
                raise

    runtime, recorded, dead_letters, _ = _make_runtime(Handler())
    runtime.settings = runtime.settings.model_copy(update={"handler_timeout_seconds": 0.03})
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    task = asyncio.create_task(runner.run(Handler, delivery))
    await asyncio.wait_for(cancelling_entered.wait(), 1)
    task.cancel()
    await asyncio.sleep(0)
    release_cleanup.set()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert len(dead_letters) == 1
    assert recorded[0].state is MessageState.UNKNOWN
    assert recorded[0].error_type == "TimeoutError"
    delivery.acknowledge.assert_awaited_once()


async def test_external_cancel_during_settlement_finishes_ack_and_propagates():
    definition = _make_definition()
    ack_entered = asyncio.Event()
    ack_release = asyncio.Event()
    ack_finished = []

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            return None

    async def slow_ack():
        ack_entered.set()
        await ack_release.wait()
        ack_finished.append(True)

    runtime, recorded, _, _ = _make_runtime(Handler())
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    delivery.acknowledge = AsyncMock(side_effect=slow_ack)
    runner = ConsumerRunner(runtime)

    task = asyncio.create_task(runner.run(Handler, delivery))
    await asyncio.wait_for(ack_entered.wait(), 1)
    task.cancel()
    await asyncio.sleep(0)
    ack_release.set()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert ack_finished == [True]
    assert len(recorded) == 1
    assert recorded[0].state is MessageState.SUCCEEDED


@pytest.mark.parametrize(
    ("exit_error", "expected_state"),
    [
        (MessageResultUnknown("exit uncertain"), MessageState.UNKNOWN),
        (
            DatabaseException(DatabaseErrorCodes.CONNECTION_FAILED).set_outcome(
                TransactionOutcome.UNKNOWN
            ),
            MessageState.UNKNOWN,
        ),
        (AfterCommitException(cause=RuntimeError("after commit")), MessageState.SUCCEEDED),
    ],
)
async def test_security_exit_explicit_unknown_escalates_succeeded_while_after_commit_keeps_succeeded(
    exit_error, expected_state
):
    definition = _make_definition()

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            return None

    async def failing_security_exit(
        proof, payload, callback, *args, audience, capability, domain=None, **kwargs
    ):
        await callback(payload, *args, **kwargs)
        raise exit_error

    runtime, recorded, dead_letters, retries = _make_runtime(
        Handler(), security_run=failing_security_exit
    )
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    status = await runner.run(Handler, delivery)

    assert status == "settled"
    assert not retries
    assert recorded[0].state is expected_state
    assert len(dead_letters) == int(expected_state is MessageState.UNKNOWN)


async def test_mq_starter_rejects_unregistered_workload_domain_even_when_consumer_disabled():
    from fixtures.cache_fixtures import cache_settings
    from framework.starter_di.definitions.enums.binding_outcome_enum import BindingOutcomeEnum
    from framework.starter_mq.model.consumer_override import ConsumerOverride
    from framework.starter_security.spi.message_security_provider import MessageSecurityProvider

    bad_definition = _make_definition(workload_domain="ghost")

    class DisabledBadHandler:
        __mq_consumer__ = bad_definition

    cache_keys = CacheKeyRegistry()
    cfg = mq_settings(
        enabled=True,
        signing_secret="test-only-signing-secret-0123456789",
        overrides={
            bad_definition.key: ConsumerOverride(enabled=False, concurrency=None, prefetch=None)
        },
    )
    cache_keys.register([], cache_settings(), resource_keys=[cfg.cache_key()])

    def validate_policy(policy):
        if policy.domain == "ghost":
            raise SecurityException(SecurityErrorCodes.CONFIGURATION)

    values = {
        MessageSecurityProvider: object(),
        CacheKeyRegistry: cache_keys,
    }
    container = SimpleNamespace(
        get_binding_diagnostics=lambda: [
            SimpleNamespace(
                component=f"{DisabledBadHandler.__module__}.{DisabledBadHandler.__qualname__}",
                outcome=BindingOutcomeEnum.SELECTED,
            )
        ],
        get_optional=lambda key: values.get(key),
    )
    starter = MQStarter(cfg, SimpleNamespace(container=container), MQService())
    with pytest.raises(SecurityException) as caught:
        await starter.open(
            components=[DisabledBadHandler],
            cache=object(),
            security=SimpleNamespace(validate_policy=validate_policy),
            database=None,
            job=None,
        )
    assert caught.value.error_code is SecurityErrorCodes.CONFIGURATION


@pytest.mark.parametrize(
    "exit_error",
    [
        AfterCommitException(cause=RuntimeError("after commit failed")),
        DatabaseException(DatabaseErrorCodes.CONNECTION_FAILED).set_outcome(
            TransactionOutcome.COMMITTED
        ),
    ],
)
@pytest.mark.parametrize(
    "handler_error",
    [
        None,
        MQException(MQErrorCodes.CAPACITY),
        MessageRejected("rejected"),
    ],
)
async def test_interceptor_exit_committed_error_settles_unknown_for_all_handler_outcomes(
    exit_error, handler_error
):
    import json

    definition = _make_definition()
    exits = []

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            if handler_error is not None:
                raise handler_error

    class OuterInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            try:
                yield
            finally:
                exits.append("outer")

    class InnerInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            try:
                yield
            finally:
                exits.append("inner")
                raise exit_error

    runtime, recorded, dead_letters, retries = _make_runtime(
        Handler(), interceptors=(OuterInterceptor(), InnerInterceptor())
    )
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    status = await runner.run(Handler, delivery)

    assert status == "settled"
    assert exits == ["inner", "outer"]
    assert not retries
    assert recorded[0].state is MessageState.UNKNOWN
    assert len(dead_letters) == 1
    delivery.acknowledge.assert_awaited_once()
    delivery.release.assert_not_awaited()
    dlq_payload = json.loads(dead_letters[0][1])
    assert dlq_payload["state"] == "unknown"
    assert dlq_payload["replayable"] is False
    assert dlq_payload["envelope"] is None
    if handler_error is None:
        assert runtime.observation_failures == 0
        assert recorded[0].error_type == type(exit_error).__name__
    else:
        assert runtime.observation_failures == 1


@pytest.mark.parametrize(
    "handler_error", [None, MQException(MQErrorCodes.CAPACITY), MessageRejected("bad")]
)
async def test_interceptor_exit_unknown_escalates_rejected_and_mixed_cancel_group(handler_error):
    import json

    definition = _make_definition()
    exits = []
    mixed = BaseExceptionGroup("mix", [asyncio.CancelledError(), MessageResultUnknown("uncertain")])

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            if handler_error is not None:
                raise handler_error

    class OuterInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            try:
                yield
            finally:
                exits.append("outer")

    class InnerInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            try:
                yield
            finally:
                exits.append("inner")
                raise mixed

    runtime, recorded, dead_letters, retries = _make_runtime(
        Handler(), interceptors=(OuterInterceptor(), InnerInterceptor())
    )
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    with pytest.raises(BaseExceptionGroup) as caught:
        await runner.run(Handler, delivery)
    assert caught.value is mixed

    assert exits == ["inner", "outer"]
    assert not retries
    assert len(dead_letters) == 1
    assert recorded[0].state is MessageState.UNKNOWN
    dlq_payload = json.loads(dead_letters[0][1])
    assert dlq_payload["state"] == "unknown"
    assert dlq_payload["replayable"] is False
    assert dlq_payload["envelope"] is None


@pytest.mark.parametrize("revoke_mode", ["revision_changed", "revoked"])
async def test_retry_and_revocation_recheck_follows_strict_event_order(revoke_mode):
    definition = _make_definition(
        retry=RetryPolicy(count=2, delay_seconds=0.01, backoff=1.0, max_delay_seconds=1.0)
    )
    events = []
    second_verify_entered = asyncio.Event()
    revocation_applied = asyncio.Event()
    state = {"calls": 0, "revoked": False, "revision": "1"}
    runs = []

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            runs.append((message.value, context.attempt, context.message_id))
            events.append(("handle", context.attempt))
            if context.attempt == 0:
                raise MQException(MQErrorCodes.CAPACITY)

    async def gated_security_run(
        proof, payload, callback, *args, audience, capability, domain=None, **kwargs
    ):
        state["calls"] += 1
        call_no = state["calls"]
        events.append(("verify_enter", call_no))
        if call_no == 2:
            second_verify_entered.set()
            await asyncio.wait_for(revocation_applied.wait(), timeout=2.0)
        events.append(("verify_check", call_no))
        if state["revoked"]:
            raise SecurityException(SecurityErrorCodes.REVOKED)
        if state["revision"] != "1":
            raise SecurityException(SecurityErrorCodes.INVALID)
        return await callback(payload, *args, **kwargs)

    runtime, recorded, dead_letters, retries = _make_runtime(
        Handler(), security_run=gated_security_run
    )
    envelope = _make_envelope(runtime.codec, definition)
    runner = ConsumerRunner(runtime)

    first_status = await runner.run(Handler, _make_delivery(runtime.codec.encode(envelope)))
    assert first_status == "settled"
    assert len(retries) == 1
    assert len(recorded) == 1
    assert (recorded[0].context.message_id, recorded[0].context.attempt, recorded[0].state) == (
        envelope.message_id,
        0,
        MessageState.RETRY,
    )

    await asyncio.sleep(0.02)
    retry_delivery = SimpleNamespace(
        body=retries[0][2],
        retry=True,
        acknowledge=AsyncMock(),
        release=AsyncMock(),
    )
    second_task = asyncio.create_task(runner.run(Handler, retry_delivery))
    try:
        await asyncio.wait_for(second_verify_entered.wait(), timeout=2.0)
        if revoke_mode == "revoked":
            state["revoked"] = True
        else:
            state["revision"] = "2"
        events.append(("revocation_applied", revoke_mode))
        revocation_applied.set()
        second_status = await asyncio.wait_for(second_task, timeout=2.0)
    finally:
        revocation_applied.set()
        if not second_task.done():
            second_task.cancel()
            await asyncio.gather(second_task, return_exceptions=True)

    assert second_status == "settled"
    assert events == [
        ("verify_enter", 1),
        ("verify_check", 1),
        ("handle", 0),
        ("verify_enter", 2),
        ("revocation_applied", revoke_mode),
        ("verify_check", 2),
    ]
    assert [(row.context.message_id, row.context.attempt, row.state) for row in recorded] == [
        (envelope.message_id, 0, MessageState.RETRY),
        (envelope.message_id, 1, MessageState.REJECTED),
    ]
    assert recorded[1].error_type == "SecurityException"
    assert runs == [(1, 0, envelope.message_id)]
    assert len(dead_letters) == 1


def _make_database_error(outcome, *, retryable=False, committed=None, after_commit=False):
    if after_commit:
        return AfterCommitException(cause=RuntimeError("after commit failed"))
    error = DatabaseException(DatabaseErrorCodes.DEADLOCK)
    if outcome is not None:
        error.set_outcome(outcome)
    if outcome not in {TransactionOutcome.COMMITTED, TransactionOutcome.UNKNOWN}:
        error.retryable = retryable
    if committed is not None:
        error.committed = committed
    return error


def _make_non_enum_outcome_database_error():
    error = DatabaseException(DatabaseErrorCodes.DEADLOCK)
    error.outcome = "rolled_back"
    error.retryable = True
    return error


def _wrap_error(cause):
    outer = RuntimeError("wrapped database failure")
    outer.__cause__ = cause
    return outer


def _rollback_with_unresolved_cause():
    error = RuntimeError("unresolved operation")
    error.__cause__ = error
    rollback = _make_database_error(TransactionOutcome.ROLLED_BACK, retryable=True)
    return ExceptionGroup("independent operations", [rollback, error])


@pytest.mark.parametrize("where", ["handler", "interceptor_exit"])
@pytest.mark.parametrize(
    (
        "error_factory",
        "expected_state",
        "expected_replay_stage",
        "expected_replay_attempt",
        "expected_retries",
        "expected_dlq",
        "expected_replayable",
    ),
    [
        pytest.param(
            lambda: _make_database_error(None, retryable=False),
            MessageState.UNKNOWN,
            "done",
            0,
            0,
            1,
            False,
            id="missing_outcome_non_retryable",
        ),
        pytest.param(
            lambda: _make_database_error(None, retryable=True),
            MessageState.UNKNOWN,
            "done",
            0,
            0,
            1,
            False,
            id="missing_outcome_retryable",
        ),
        pytest.param(
            lambda: _make_database_error(TransactionOutcome.NOT_EXECUTED, retryable=True),
            MessageState.RETRY,
            "ready",
            1,
            1,
            0,
            None,
            id="not_executed_retryable",
        ),
        pytest.param(
            lambda: _make_database_error(TransactionOutcome.NOT_EXECUTED, retryable=False),
            MessageState.REJECTED,
            "done",
            0,
            0,
            1,
            True,
            id="not_executed_non_retryable",
        ),
        pytest.param(
            lambda: _make_database_error(TransactionOutcome.ROLLED_BACK, retryable=True),
            MessageState.RETRY,
            "ready",
            1,
            1,
            0,
            None,
            id="rolled_back_retryable",
        ),
        pytest.param(
            lambda: _make_database_error(TransactionOutcome.ROLLED_BACK, retryable=False),
            MessageState.REJECTED,
            "done",
            0,
            0,
            1,
            True,
            id="rolled_back_non_retryable",
        ),
        pytest.param(
            lambda: _make_database_error(TransactionOutcome.COMMITTED),
            MessageState.UNKNOWN,
            "done",
            0,
            0,
            1,
            False,
            id="committed",
        ),
        pytest.param(
            lambda: _make_database_error(TransactionOutcome.COMMITTED, after_commit=True),
            MessageState.UNKNOWN,
            "done",
            0,
            0,
            1,
            False,
            id="after_commit",
        ),
        pytest.param(
            lambda: _make_database_error(TransactionOutcome.UNKNOWN),
            MessageState.UNKNOWN,
            "done",
            0,
            0,
            1,
            False,
            id="unknown",
        ),
        pytest.param(
            lambda: _make_database_error(
                TransactionOutcome.ROLLED_BACK, retryable=True, committed=True
            ),
            MessageState.UNKNOWN,
            "done",
            0,
            0,
            1,
            False,
            id="contradictory_committed_rolled_back",
        ),
        pytest.param(
            lambda: _make_non_enum_outcome_database_error(),
            MessageState.UNKNOWN,
            "done",
            0,
            0,
            1,
            False,
            id="non_enum_outcome_string",
        ),
        pytest.param(
            lambda: _wrap_error(_make_database_error(None, retryable=True)),
            MessageState.UNKNOWN,
            "done",
            0,
            0,
            1,
            False,
            id="wrapped_missing_outcome",
        ),
        pytest.param(
            lambda: _wrap_error(
                _make_database_error(TransactionOutcome.ROLLED_BACK, retryable=False)
            ),
            MessageState.REJECTED,
            "done",
            0,
            0,
            1,
            True,
            id="wrapped_rolled_back_non_retryable",
        ),
        pytest.param(
            lambda: ExceptionGroup(
                "conflicting_outcomes",
                [
                    _make_database_error(TransactionOutcome.ROLLED_BACK, retryable=True),
                    _make_database_error(TransactionOutcome.COMMITTED),
                ],
            ),
            MessageState.UNKNOWN,
            "done",
            0,
            0,
            1,
            False,
            id="contradictory_group",
        ),
        pytest.param(
            lambda: ExceptionGroup(
                "mixed effects",
                [
                    _make_database_error(TransactionOutcome.ROLLED_BACK, retryable=True),
                    ExceptionGroup("other operation", [ValueError("no result")]),
                ],
            ),
            MessageState.UNKNOWN,
            "done",
            0,
            0,
            1,
            False,
            id="rollback_and_unclassified_branch",
        ),
        pytest.param(
            _rollback_with_unresolved_cause,
            MessageState.UNKNOWN,
            "done",
            0,
            0,
            1,
            False,
            id="rollback_and_unresolved_cause",
        ),
        pytest.param(
            lambda: ExceptionGroup(
                "mixed effects",
                [
                    RuntimeError("no result"),
                    _make_database_error(TransactionOutcome.NOT_EXECUTED),
                ],
            ),
            MessageState.UNKNOWN,
            "done",
            0,
            0,
            1,
            False,
            id="unclassified_branch_and_non_retryable_database_failure",
        ),
        pytest.param(
            lambda: ExceptionGroup(
                "mixed_retryability",
                [
                    _make_database_error(TransactionOutcome.ROLLED_BACK, retryable=True),
                    _make_database_error(TransactionOutcome.NOT_EXECUTED, retryable=False),
                ],
            ),
            MessageState.REJECTED,
            "done",
            0,
            0,
            1,
            True,
            id="mixed_uncommitted_non_retryable",
        ),
    ],
)
async def test_database_outcome_settlement_matrix_across_handler_and_interceptor_exit(
    where,
    error_factory,
    expected_state,
    expected_replay_stage,
    expected_replay_attempt,
    expected_retries,
    expected_dlq,
    expected_replayable,
):
    import json

    error = error_factory()
    definition = _make_definition()
    calls = []

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            calls.append(context.attempt)
            if where == "handler":
                raise error

    class TransactionInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            yield
            if where == "interceptor_exit":
                raise error

    runtime, recorded, dead_letters, retries = _make_runtime(
        Handler(), interceptors=(TransactionInterceptor(),)
    )
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    runner = ConsumerRunner(runtime)

    status = await asyncio.wait_for(runner.run(Handler, delivery), timeout=2)

    assert calls == [0]
    runtime.replay.lock_obj.release.assert_awaited_once()
    key = runtime.replay.key(definition, envelope, instance=None)
    persisted = runtime.replay.records[key]
    assert status == "settled"
    assert persisted["stage"] == expected_replay_stage
    assert persisted["attempt"] == expected_replay_attempt
    assert len(recorded) == 1
    assert recorded[0].state is expected_state
    assert recorded[0].error_type == type(error).__name__
    assert len(retries) == expected_retries
    assert len(dead_letters) == expected_dlq
    assert delivery.acknowledge.await_count == 1
    assert delivery.release.await_count == 0
    assert runtime.observation_failures == 0
    if expected_dlq == 1:
        dlq_payload = json.loads(dead_letters[0][1])
        assert dlq_payload["state"] == expected_state.value
        assert dlq_payload["replayable"] is expected_replayable
        assert (dlq_payload["envelope"] is None) is (not expected_replayable)
        assert dlq_payload["error_type"] == type(error).__name__


async def test_interceptor_exit_observation_error_stays_independent_from_transaction_settlement():
    definition = _make_definition()

    # 1. 处理器成功 + 观测拦截器抛普通异常：保持 SUCCEEDED 并计为独立清理错误。
    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            return None

    class MetricsInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            try:
                yield
            finally:
                raise RuntimeError("metrics flush failed")

    runtime, recorded, dead_letters, retries = _make_runtime(
        Handler(), interceptors=(MetricsInterceptor(),)
    )
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    status = await ConsumerRunner(runtime).run(Handler, delivery)

    key = runtime.replay.key(definition, envelope, instance=None)
    assert status == "settled"
    assert runtime.replay.records[key]["stage"] == "done"
    assert recorded[0].state is MessageState.SUCCEEDED
    assert recorded[0].error_type is None
    assert recorded[0].observation_error_types == ("RuntimeError",)
    assert runtime.observation_failures == 1
    assert not retries and not dead_letters
    delivery.acknowledge.assert_awaited_once()

    # 2. 内层事务拦截器回滚可重试 + 外层观测拦截器抛错：外层看到回滚异常、按 RETRY 结算且单独记录观测错误。
    outer_seen = []

    class OuterMetricsInterceptor:
        def enter(self, context):
            class _Manager:
                async def __aenter__(self):
                    return None

                async def __aexit__(self, exc_type, exc, tb):
                    outer_seen.append(exc_type)
                    raise RuntimeError("metrics flush failed")

            return _Manager()

    class InnerTransactionInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            yield
            raise _make_database_error(TransactionOutcome.ROLLED_BACK, retryable=True)

    runtime2, recorded2, dead_letters2, retries2 = _make_runtime(
        Handler(), interceptors=(OuterMetricsInterceptor(), InnerTransactionInterceptor())
    )
    env2 = _make_envelope(runtime2.codec, definition)
    delivery2 = _make_delivery(runtime2.codec.encode(env2))
    status2 = await ConsumerRunner(runtime2).run(Handler, delivery2)

    assert status2 == "settled"
    assert outer_seen == [DatabaseException]
    assert recorded2[0].state is MessageState.RETRY
    assert recorded2[0].error_type == "DatabaseException"
    assert recorded2[0].observation_error_types == ("RuntimeError",)
    assert runtime2.observation_failures == 1
    assert len(retries2) == 1
    assert not dead_letters2
    delivery2.acknowledge.assert_awaited_once()


async def test_observation_failure_does_not_mask_handler_rollback():
    definition = _make_definition()

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            raise _make_database_error(TransactionOutcome.ROLLED_BACK, retryable=True)

    class Metrics:
        @asynccontextmanager
        async def enter(self, context):
            try:
                yield
            finally:
                raise RuntimeError("metrics failed")

    runtime, recorded, dead_letters, retries = _make_runtime(Handler(), interceptors=(Metrics(),))
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    async with asyncio.timeout(2):
        assert await ConsumerRunner(runtime).run(Handler, delivery) == "settled"

    assert [row.state for row in recorded] == [MessageState.RETRY]
    assert recorded[0].observation_error_types == ("RuntimeError",)
    assert len(retries) == 1
    assert not dead_letters
    delivery.acknowledge.assert_awaited_once()


async def test_interceptor_exit_never_downgrades_rejected_or_unknown():
    definition = _make_definition()

    # 1. 业务明确拒绝后，拦截器退出抛可重试回滚不得升级为重试。
    class RejectingHandler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            raise MessageRejected("invalid business state")

    class RollbackInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            try:
                yield
            finally:
                raise _make_database_error(TransactionOutcome.ROLLED_BACK, retryable=True)

    runtime, recorded, dead_letters, retries = _make_runtime(
        RejectingHandler(), interceptors=(RollbackInterceptor(),)
    )
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    assert await ConsumerRunner(runtime).run(RejectingHandler, delivery) == "settled"
    assert recorded[0].state is MessageState.REJECTED
    assert not retries
    assert len(dead_letters) == 1
    delivery.acknowledge.assert_awaited_once()

    # 2. 内层退出已转 UNKNOWN，外层再抛可重试回滚不得降级。
    class OkHandler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            return None

    class CommittedInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            yield
            raise _make_database_error(TransactionOutcome.COMMITTED)

    runtime2, recorded2, dead_letters2, retries2 = _make_runtime(
        OkHandler(), interceptors=(RollbackInterceptor(), CommittedInterceptor())
    )
    env2 = _make_envelope(runtime2.codec, definition)
    delivery2 = _make_delivery(runtime2.codec.encode(env2))
    assert await ConsumerRunner(runtime2).run(OkHandler, delivery2) == "settled"
    assert recorded2[0].state is MessageState.UNKNOWN
    assert not retries2
    assert len(dead_letters2) == 1
    delivery2.acknowledge.assert_awaited_once()


@pytest.mark.parametrize(
    ("error", "expected_state", "expected_retries", "expected_dlq"),
    [
        (RuntimeError("after write"), MessageState.UNKNOWN, 0, 1),
        (ValueError("after write"), MessageState.UNKNOWN, 0, 1),
        (ExceptionGroup("batch", [RuntimeError(), ValueError()]), MessageState.UNKNOWN, 0, 1),
        (
            ExceptionGroup("batch", [MessageRejected(), ValueError()]),
            MessageState.UNKNOWN,
            0,
            1,
        ),
        (
            ExceptionGroup("batch", [MQException(MQErrorCodes.CAPACITY), RuntimeError()]),
            MessageState.UNKNOWN,
            0,
            1,
        ),
        (TimeoutError("downstream rpc timeout"), MessageState.UNKNOWN, 0, 1),
        (ConnectionResetError("peer reset after write"), MessageState.UNKNOWN, 0, 1),
        (MQException(MQErrorCodes.ERROR), MessageState.UNKNOWN, 0, 1),
        (MQException(MQErrorCodes.UNKNOWN), MessageState.UNKNOWN, 0, 1),
        (MQException(MQErrorCodes.CONFIRMATION), MessageState.UNKNOWN, 0, 1),
        (
            ExceptionGroup("batch", [ValueError("ok"), DatabaseException()]),
            MessageState.UNKNOWN,
            0,
            1,
        ),
        (MQException(MQErrorCodes.CAPACITY), MessageState.RETRY, 1, 0),
        (MQException(MQErrorCodes.CLOSED), MessageState.RETRY, 1, 0),
        (MQException(MQErrorCodes.CAPACITY, cause=TimeoutError()), MessageState.RETRY, 1, 0),
        (MQException(MQErrorCodes.DECLARATION, cause=ValueError()), MessageState.REJECTED, 0, 1),
        (MQException(MQErrorCodes.INVALID), MessageState.REJECTED, 0, 1),
        (MessageNotAccepted(), MessageState.RETRY, 1, 0),
        (
            ExceptionGroup("batch", [MessageRejected(), MessageNotAccepted()]),
            MessageState.REJECTED,
            0,
            1,
        ),
        (
            ExceptionGroup("batch", [RuntimeError(), MessageNotAccepted()]),
            MessageState.UNKNOWN,
            0,
            1,
        ),
        (
            ExceptionGroup("batch", [MessageResultUnknown(), MessageNotAccepted()]),
            MessageState.UNKNOWN,
            0,
            1,
        ),
        (
            ExceptionGroup(
                "batch",
                [_make_database_error(TransactionOutcome.COMMITTED), MessageNotAccepted()],
            ),
            MessageState.UNKNOWN,
            0,
            1,
        ),
        (
            ExceptionGroup(
                "batch",
                [
                    _make_database_error(TransactionOutcome.ROLLED_BACK, committed=True),
                    MessageNotAccepted(),
                ],
            ),
            MessageState.UNKNOWN,
            0,
            1,
        ),
        (MessageRejected(), MessageState.REJECTED, 0, 1),
    ],
)
async def test_handler_uncertain_and_definite_non_database_errors_follow_classifier_rules(
    error, expected_state, expected_retries, expected_dlq
):
    import json

    definition = _make_definition()
    writes = []

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            writes.append(context.message_id)
            raise error

    runtime, recorded, dead_letters, retries = _make_runtime(Handler())
    runner = ConsumerRunner(runtime)
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    async with asyncio.timeout(2):
        assert await runner.run(Handler, delivery) == "settled"
        duplicate = _make_delivery(delivery.body)
        assert await runner.run(Handler, duplicate) == "settled"

    assert writes == [envelope.message_id]
    assert [record.state for record in recorded] == [expected_state]
    assert len(retries) == expected_retries
    assert len(dead_letters) == expected_dlq
    assert runtime.duplicates == 1
    for item in (delivery, duplicate):
        item.acknowledge.assert_awaited_once()
        item.release.assert_not_awaited()
    assert runtime.replay.lock_obj.release.await_count == 2
    key = runtime.replay.key(definition, envelope, instance=None)
    persisted = runtime.replay.records[key]
    if expected_dlq == 1:
        assert (persisted["stage"], persisted["attempt"]) == ("done", 0)
        dlq_payload = json.loads(dead_letters[0][1])
        assert dlq_payload["state"] == expected_state.value
        assert dlq_payload["replayable"] is (expected_state is MessageState.REJECTED)
        assert (dlq_payload["envelope"] is None) is (expected_state is MessageState.UNKNOWN)
    else:
        assert (persisted["stage"], persisted["attempt"]) == ("ready", 1)


async def test_redelivery_after_unknown_dead_letter_failure_repeats_only_settlement():
    import json

    definition = _make_definition()
    writes = []

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            writes.append(context.message_id)
            raise RuntimeError("after write")

    runtime, recorded, dead_letters, retries = _make_runtime(Handler())
    runner = ConsumerRunner(runtime)
    envelope = _make_envelope(runtime.codec, definition)
    first = _make_delivery(runtime.codec.encode(envelope))
    second = _make_delivery(first.body)
    key = runtime.replay.key(definition, envelope, instance=None)
    persist = runtime.backend.dead_letter
    runtime.backend.dead_letter = AsyncMock(side_effect=OSError("unavailable"))
    async with asyncio.timeout(2):
        assert await runner.run(Handler, first) == "halt"
        first.acknowledge.assert_not_awaited()
        first.release.assert_awaited_once()
        pending = runtime.replay.records[key]
        assert (pending["stage"], pending["state"]) == ("settle", "unknown")
        runtime.backend.dead_letter = persist
        assert await runner.run(Handler, second) == "settled"

    assert writes == [envelope.message_id]
    assert [row.state for row in recorded] == [MessageState.UNKNOWN]
    assert runtime.replay.records[key]["stage"] == "done"
    assert not retries
    assert len(dead_letters) == 1
    payload = json.loads(dead_letters[0][1])
    assert payload["replayable"] is False
    assert payload["envelope"] is None
    second.acknowledge.assert_awaited_once()
    second.release.assert_not_awaited()
    assert runtime.replay.lock_obj.release.await_count == 2


@pytest.mark.parametrize(
    ("error", "state"),
    [(MessageRejected(), MessageState.REJECTED), (RuntimeError(), MessageState.RETRY)],
)
async def test_interceptor_entry_failure_does_not_run_handler(error, state):
    definition = _make_definition()

    class Handler:
        __mq_consumer__ = definition
        handle = AsyncMock()

    manager = AsyncMock()
    manager.__aenter__.side_effect = error
    gate = SimpleNamespace(enter=lambda context: manager)
    runtime, recorded, dead_letters, retries = _make_runtime(Handler(), interceptors=(gate,))
    envelope = _make_envelope(runtime.codec, definition)
    delivery = _make_delivery(runtime.codec.encode(envelope))
    async with asyncio.timeout(2):
        assert await ConsumerRunner(runtime).run(Handler, delivery) == "settled"

    Handler.handle.assert_not_awaited()
    assert [record.state for record in recorded] == [state]
    manager.__aexit__.assert_not_awaited()
    assert (len(retries), len(dead_letters)) == ((1, 0) if state is MessageState.RETRY else (0, 1))
    delivery.acknowledge.assert_awaited_once()
    runtime.replay.lock_obj.release.assert_awaited_once()


async def test_interceptor_exit_retryable_database_error_respects_retry_budget():
    import json

    definition = _make_definition(
        retry=RetryPolicy(count=1, delay_seconds=1.0, backoff=2.0, max_delay_seconds=4.0)
    )

    class Handler:
        __mq_consumer__ = definition

        async def handle(self, message, context):
            return None

    class TransactionInterceptor:
        @asynccontextmanager
        async def enter(self, context):
            yield
            raise _make_database_error(TransactionOutcome.ROLLED_BACK, retryable=True)

    runtime, recorded, dead_letters, retries = _make_runtime(
        Handler(), interceptors=(TransactionInterceptor(),)
    )
    envelope = _make_envelope(runtime.codec, definition, attempt=1)
    key = runtime.replay.key(definition, envelope, instance=None)
    runtime.replay.records[key] = {
        "digest": runtime.codec.digest(envelope),
        "stage": "ready",
        "attempt": 1,
    }
    delivery = _make_delivery(runtime.codec.encode(envelope))
    delivery.retry = True

    status = await ConsumerRunner(runtime).run(Handler, delivery)

    assert status == "settled"
    assert runtime.replay.records[key]["stage"] == "done"
    assert recorded[0].state is MessageState.RETRY
    assert not retries
    assert len(dead_letters) == 1
    delivery.acknowledge.assert_awaited_once()
    dlq_payload = json.loads(dead_letters[0][1])
    assert dlq_payload["state"] == "retry"
    assert dlq_payload["replayable"] is True
    assert dlq_payload["envelope"] is not None

import asyncio
import json
import runpy
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pymysql
import pytest
from starter_mq import test_consumer_settlement as mq

from framework.starter_database.exception.after_commit_exception import AfterCommitException
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.transaction.transaction_manager import TransactionManager
from framework.starter_job.core.job_runtime import JobRuntime
from framework.starter_job.definitions.enums.job_state import JobState
from framework.starter_job.exception.job_result_unknown import JobResultUnknown
from framework.starter_job.handler.job_handler import JobHandler
from framework.starter_mq.core.backend_capabilities import MessageMode, MQBackend
from framework.starter_mq.core.consumer_runner import ConsumerRunner
from framework.starter_mq.core.mq_service import MQService
from framework.starter_mq.definitions.constants.mq_error_codes import MQErrorCodes
from framework.starter_mq.definitions.enums.message_state import MessageState
from framework.starter_mq.exception.message_result_unknown import MessageResultUnknown
from framework.starter_mq.exception.mq_exception import MQException
from framework.starter_security.bizlog.biz_log_service import BizLogService
from framework.starter_security.bizlog.transaction_errors import (
    database_outcome,
    iter_transaction_errors,
)
from module_system.framework.notification.channel.enqueue_error_classifier import (
    enqueue_error_outcome,
)
from module_system.service.auth.auth_admin_auth_service_impl import AuthAdminAuthServiceImpl
from module_system.service.sms.sms_code_service_impl import SmsCodeServiceImpl
from starter_job import test_job_settlement as jobs

pytestmark = pytest.mark.unit


@pytest.fixture
def transactions():
    entry = SimpleNamespace(
        engine=SimpleNamespace(dialect="mysql"),
        source=SimpleNamespace(name="primary", role="primary"),
        statement_timeout_seconds=1,
        cleanup_timeout_seconds=1,
    )
    registry = SimpleNamespace(
        settings=SimpleNamespace(after_commit_result_limit=2),
        require_ready=Mock(),
        acquire=Mock(return_value=entry),
    )
    manager = TransactionManager(
        registry, SimpleNamespace(current=lambda: None, mark_written=Mock()), None
    )

    def session():
        return SimpleNamespace(
            begin=AsyncMock(),
            flush=AsyncMock(),
            commit=AsyncMock(),
            rollback=AsyncMock(),
            sync_session=SimpleNamespace(boundary=nullcontext),
            _timed_out=False,
        )

    outer, inner = session(), session()
    inner.commit.side_effect = ConnectionResetError()
    manager._session = Mock(side_effect=[outer, inner])
    manager._close_session = AsyncMock()
    return manager, outer, inner


async def _fail_after_inner_commit(manager, mode):
    async with manager.transaction():
        if mode == "clean":
            raise pymysql.err.OperationalError(1213, "deadlock")
        try:
            async with manager.transaction(propagation="requires_new"):
                pass
        except DatabaseException as inner:
            assert inner.outcome is TransactionOutcome.UNKNOWN
            if mode == "direct":
                raise
            if mode == "implicit":
                raise pymysql.err.OperationalError(1213, "deadlock")
            if mode == "explicit":
                raise pymysql.err.OperationalError(1213, "deadlock") from inner
            wrapper = RuntimeError("private detail")
            wrapper.__cause__ = inner
        outer = DatabaseException()
        outer.retryable = True
        raise outer from wrapper


@pytest.mark.parametrize("mode", ["implicit", "explicit", "wrapped", "direct", "clean"])
async def test_consumer_retries_only_without_an_independent_unknown_commit(transactions, mode):
    manager, outer, inner = transactions

    class Handler:
        __mq_consumer__ = mq._make_definition()

        async def handle(self, message, context):
            await _fail_after_inner_commit(manager, mode)

    runtime, records, dead, retries = mq._make_runtime(Handler())
    envelope = mq._make_envelope(runtime.codec, Handler.__mq_consumer__)
    delivery = mq._make_delivery(runtime.codec.encode(envelope))
    async with asyncio.timeout(3):
        assert await ConsumerRunner(runtime).run(Handler, delivery) == "settled"
    outer.rollback.assert_awaited_once()
    delivery.acknowledge.assert_awaited_once()
    delivery.release.assert_not_awaited()
    if mode == "clean":
        inner.commit.assert_not_awaited()
        assert [record.state for record in records] == [MessageState.RETRY]
        assert len(retries) == 1 and not dead
    else:
        inner.commit.assert_awaited_once()
        assert [record.state for record in records] == [MessageState.UNKNOWN]
        assert not retries and len(dead) == 1
        payload = json.loads(dead[0][1])
        assert payload["replayable"] is False and payload["envelope"] is None


@pytest.mark.parametrize("mode", ["implicit", "explicit", "wrapped", "direct", "clean"])
async def test_job_retry_requires_a_definite_rollback_of_all_work(transactions, mode):
    manager, outer, inner = transactions

    class Handler(JobHandler):
        async def execute(self, parameters, context):
            await _fail_after_inner_commit(manager, mode)

    request = jobs._make_request()
    runtime, _, lease, records = jobs._make_runtime_and_invoker(Handler())
    runtime.definitions.get_definition.return_value = request.definition
    async with asyncio.timeout(3):
        await runtime._execute_request(request, lease)
    outer.rollback.assert_awaited_once()
    assert runtime.owner and runtime.lease is lease and lease.is_valid
    if mode == "clean":
        inner.commit.assert_not_awaited()
        assert [record.state for record in records] == [JobState.FAILED]
        runtime.requests.retry.assert_awaited_once()
        retry, owner = runtime.requests.retry.await_args.args
        assert (retry.attempt, owner) == (request.attempt + 1, lease.owner_token)
        runtime.requests.finish.assert_not_awaited()
    else:
        inner.commit.assert_awaited_once()
        assert [record.state for record in records] == [JobState.UNKNOWN]
        runtime.requests.retry.assert_not_awaited()
        runtime.requests.finish.assert_awaited_once_with(
            request.request_id, lease.owner_token, JobState.UNKNOWN
        )


@pytest.mark.parametrize("mode", ["implicit", "wrapped", "close", "clean"])
async def test_audit_keeps_the_reservation_for_an_independent_unknown_commit(transactions, mode):
    manager, outer, inner = transactions
    if mode == "close":
        manager._close_session.side_effect = [None, DatabaseException(context={"phase": "close"})]
    provider = SimpleNamespace(finalize=AsyncMock(), cancel=AsyncMock())
    audit = BizLogService(
        SimpleNamespace(provider_timeout_seconds=1, bizlog_max_length=128),
        provider,
        None,
        None,
        SimpleNamespace(render_text=lambda text, values: text),
    )
    spec = SimpleNamespace(condition=None, biz_no="ref", success="ok", fail="failed", extra=None)
    async with asyncio.timeout(3):
        with pytest.raises(DatabaseException) as failure:
            async with audit._settlement() as pending:
                pending.append((spec, None, "reservation", 0, {}, None))
                await _fail_after_inner_commit(manager, mode)
    outer.rollback.assert_awaited_once()
    assert failure.value.outcome is TransactionOutcome.ROLLED_BACK
    provider.cancel.assert_not_awaited()
    if mode == "clean":
        provider.finalize.assert_awaited_once()
        assert provider.finalize.await_args.args[1].result == "failure"
    else:
        inner.commit.assert_awaited_once()
        provider.finalize.assert_not_awaited()
        assert failure.value.retryable is False
        cause = failure.value.__cause__
        evidence = cause.exceptions if isinstance(cause, BaseExceptionGroup) else (cause,)
        assert [item.outcome for item in evidence].count(TransactionOutcome.UNKNOWN) == 1


def _build_memory_transactions(session_count: int = 2):
    entry = SimpleNamespace(
        engine=SimpleNamespace(dialect=SimpleNamespace(name="mysql")),
        source=SimpleNamespace(name="primary", role="primary"),
        statement_timeout_seconds=2,
        cleanup_timeout_seconds=2,
    )
    registry = SimpleNamespace(
        settings=SimpleNamespace(after_commit_result_limit=5),
        require_ready=Mock(),
        acquire=Mock(return_value=entry),
    )
    manager = TransactionManager(
        registry,
        SimpleNamespace(
            current=lambda: None, mark_written=Mock(), scope=lambda **kw: nullcontext()
        ),
        None,
    )

    def make_session():
        return SimpleNamespace(
            begin=AsyncMock(),
            flush=AsyncMock(),
            commit=AsyncMock(),
            rollback=AsyncMock(),
            sync_session=SimpleNamespace(boundary=nullcontext),
            _timed_out=False,
        )

    sessions = [make_session() for _ in range(session_count)]
    manager._session = Mock(side_effect=sessions)
    manager._close_session = AsyncMock()
    return manager, sessions


async def _run_settlement_scenario(mode: str, signal_cls: type[BaseException], effects: list[str]):
    manager, sessions = _build_memory_transactions(3 if mode == "three_level" else 2)
    outer, inner = sessions[0], sessions[1]

    def on_inner_commit():
        effects.append("effect")
        if mode not in ("commit_ok", "three_level"):
            raise ConnectionResetError()

    if mode == "three_level":
        sessions[2].commit.side_effect = on_inner_commit
    else:
        inner.commit.side_effect = on_inner_commit

    def deadlock():
        return pymysql.err.OperationalError(1213, "deadlock")

    try:
        async with manager.transaction():
            if mode == "clean":
                effects.append("effect")
                raise deadlock()
            if mode == "three_level":
                async with manager.transaction(propagation="requires_new"):
                    async with manager.transaction(propagation="requires_new"):
                        pass
                raise deadlock()
            if mode in ("signal_only", "signal", "signal_implicit", "mixed", "mixed_direct"):
                try:
                    effects.append("effect")
                    raise signal_cls("opaque-signal-secret")
                except signal_cls as signal:
                    if mode == "signal_only":
                        raise
                    if mode == "signal":
                        raise deadlock() from signal
                    if mode == "signal_implicit":
                        raise deadlock()
                    if mode == "mixed":
                        raise deadlock() from ExceptionGroup(
                            "both",
                            [
                                signal,
                                DatabaseException().set_outcome(TransactionOutcome.ROLLED_BACK),
                            ],
                        )
                    raise ExceptionGroup("both", [signal, deadlock()])
            try:
                async with manager.transaction(propagation="requires_new"):
                    pass
            except DatabaseException as inner_error:
                assert inner_error.outcome is TransactionOutcome.UNKNOWN
                if mode != "catch_continue":
                    raise
            raise deadlock()
    except BaseException:
        outer.rollback.assert_awaited_once()
        raise


@pytest.mark.parametrize("mode", ["clean", "commit_ok", "three_level", "catch_continue"])
async def test_owner_recovery_checks_independent_transaction_results(mode):
    with pytest.raises(DatabaseException) as raised:
        await _run_settlement_scenario(mode, JobResultUnknown, [])
    assert raised.value.outcome is TransactionOutcome.ROLLED_BACK
    assert JobRuntime._is_fatal_failure(raised.value) is (mode != "clean")


@pytest.mark.parametrize(
    "mode",
    [
        "clean",
        "commit_ok",
        "catch_continue",
        "three_level",
        "signal_only",
        "signal",
        "signal_implicit",
        "mixed",
        "mixed_direct",
    ],
)
async def test_mq_and_job_replay_only_when_no_independent_commit_or_unknown_signal_occurred(mode):
    mq_effects: list[str] = []
    job_effects: list[str] = []

    class Consumer:
        __mq_consumer__ = mq._make_definition(
            retry=mq.RetryPolicy(count=2, delay_seconds=0.01, backoff=1.0, max_delay_seconds=1.0)
        )

        async def handle(self, message, context):
            await _run_settlement_scenario(mode, MessageResultUnknown, mq_effects)

    runtime, records, dead, retries = mq._make_runtime(Consumer())
    runner = ConsumerRunner(runtime)
    envelope = mq._make_envelope(runtime.codec, Consumer.__mq_consumer__)
    delivery = mq._make_delivery(runtime.codec.encode(envelope))

    class Handler(JobHandler):
        async def execute(self, parameters, context):
            await _run_settlement_scenario(mode, JobResultUnknown, job_effects)

    request = jobs._make_request()
    job_runtime, _, lease, job_records = jobs._make_runtime_and_invoker(Handler())
    job_runtime.definitions.get_definition.return_value = request.definition

    async with asyncio.timeout(5):
        assert await runner.run(Consumer, delivery) == "settled"
        await job_runtime._execute_request(request, lease)
        if retries:
            await asyncio.sleep(0.05)
            retry_delivery = mq._make_delivery(retries[0][2])
            retry_delivery.retry = True
            assert await runner.run(Consumer, retry_delivery) == "settled"
        if job_runtime.requests.retry.await_count:
            next_request, owner = job_runtime.requests.retry.await_args.args
            assert next_request.request_id == request.request_id and owner == lease.owner_token
            await job_runtime._execute_request(next_request, lease)

    notification_effects: list[str] = []
    with pytest.raises(BaseException) as caught:
        await _run_settlement_scenario(mode, MessageResultUnknown, notification_effects)
    notice_outcome = enqueue_error_outcome(caught.value)

    if mode == "clean":
        assert [(r.context.attempt, r.state) for r in records] == [
            (0, MessageState.RETRY),
            (1, MessageState.RETRY),
        ]
        assert len(mq_effects) == 2
        assert [r.state for r in job_records] == [JobState.FAILED, JobState.FAILED]
        assert len(job_effects) == 2
        assert notice_outcome is TransactionOutcome.ROLLED_BACK
    else:
        assert [(r.context.attempt, r.state) for r in records] == [(0, MessageState.UNKNOWN)]
        assert not retries and len(dead) == 1
        assert json.loads(dead[0][1])["replayable"] is False
        assert len(mq_effects) == 1
        assert [r.state for r in job_records] == [JobState.UNKNOWN]
        job_runtime.requests.retry.assert_not_awaited()
        job_runtime.requests.finish.assert_awaited_once_with(
            request.request_id, lease.owner_token, JobState.UNKNOWN
        )
        assert len(job_effects) == 1
        assert notice_outcome is TransactionOutcome.UNKNOWN


@pytest.mark.parametrize("case", ["outer_commit", "inner_commit", "unknown", "commit_ok", "clean"])
async def test_audit_confirms_success_only_when_outer_transaction_committed(case):
    manager, (outer, inner) = _build_memory_transactions(2)
    if case == "unknown":
        inner.commit.side_effect = ConnectionResetError()
    if case in ("outer_commit", "inner_commit", "unknown"):
        manager._close_session.side_effect = [DatabaseException(context={"phase": "close"}), None]
    provider = SimpleNamespace(finalize=AsyncMock(), cancel=AsyncMock())
    audit = BizLogService(
        SimpleNamespace(provider_timeout_seconds=1, bizlog_max_length=128),
        provider,
        None,
        None,
        SimpleNamespace(render_text=lambda text, values: text),
    )
    spec = SimpleNamespace(condition=None, biz_no="ref", success="ok", fail="failed", extra=None)

    async with asyncio.timeout(5):
        with pytest.raises(DatabaseException) as failure:
            async with audit._settlement() as pending:
                pending.append((spec, None, "reservation", 0, {}, None))
                async with manager.transaction():
                    if case == "clean":
                        raise pymysql.err.OperationalError(1213, "deadlock")
                    if case != "outer_commit":
                        async with manager.transaction(propagation="requires_new"):
                            pass
                    if case == "commit_ok":
                        raise pymysql.err.OperationalError(1213, "deadlock")

    aggregated = database_outcome(iter_transaction_errors(failure.value))
    provider.cancel.assert_not_awaited()
    if case == "outer_commit":
        assert outer.commit.await_count == 1 and outer.rollback.await_count == 0
        assert aggregated is TransactionOutcome.COMMITTED
        provider.finalize.assert_awaited_once()
        assert provider.finalize.await_args.args[1].result == "success"
    elif case == "clean":
        assert outer.commit.await_count == 0 and outer.rollback.await_count == 1
        assert aggregated is TransactionOutcome.ROLLED_BACK
        provider.finalize.assert_awaited_once()
        assert provider.finalize.await_args.args[1].result == "failure"
    else:
        assert outer.commit.await_count == 0 and outer.rollback.await_count == 1
        assert aggregated is TransactionOutcome.UNKNOWN
        provider.finalize.assert_not_awaited()


async def test_after_commit_publish_capacity_invalidates_sms_challenge_and_mixed_keeps_unknown():
    sms_module = SimpleNamespace(
        **runpy.run_path(
            str(
                Path(__file__).resolve().parents[2]
                / "module_system"
                / "test_sms_code_challenge_security.py"
            )
        )
    )
    manager, _ = _build_memory_transactions(1)
    manager._session = Mock(side_effect=lambda *args, **kwargs: _build_memory_transactions(1)[1][0])
    mq_service = MQService()
    envelope = SimpleNamespace(destination="events", message_id="synthetic")
    mq_service.prepare = AsyncMock(
        return_value=SimpleNamespace(mode=MessageMode.STREAM, envelope=envelope)
    )
    mq_service.runtime = SimpleNamespace(
        phase="ready",
        database=manager,
        wait_ready=AsyncMock(),
        settings=SimpleNamespace(backend=MQBackend.REDIS, command_timeout_seconds=0.02),
        publish_slots=asyncio.Semaphore(0),
        codec=SimpleNamespace(decode=Mock(return_value=envelope), encode=Mock(return_value=b"x")),
        backend=SimpleNamespace(publish=AsyncMock()),
    )

    async def dispatch(command):
        await mq_service.publish_after_commit(command)

    service, stored, sender, _ = sms_module._build_service(sender_side_effect=dispatch)
    service.database = manager

    async with asyncio.timeout(5):
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sms_module.ApplicationContext, "lookup", lambda _cls: service.database)
            length = await service.send_sms_code(
                sms_module.SmsCodeSendReqDTO(
                    mobile="13800138000",
                    scene=sms_module.SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                    create_ip="127.0.0.1",
                    user_id=7,
                    credential_revision=2,
                )
            )
            assert length == 6
            assert mq_service.runtime.backend.publish.await_count == 0
            assert len(stored) == 1 and stored[0].invalidated is True
            code = sender.await_args.args[0].template_params["code"]
            with pytest.raises(sms_module.ServiceException) as consumed:
                await service.use_sms_code(
                    sms_module.SmsCodeUseReqDTO(
                        mobile="13800138000",
                        scene=sms_module.SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                        code=code,
                        used_ip="127.0.0.1",
                        user_id=7,
                        credential_revision=2,
                    )
                )
            assert consumed.value.error_code is sms_module.ErrorCodeConstants.SMS_CODE_NOT_CORRECT
            assert stored[0].used is False

        # 混合提交后回调中只要任一分支未知，短信与邮件分类均不得判明确拒绝；空原因同理。
        mixed_manager, _ = _build_memory_transactions(1)
        with pytest.raises(AfterCommitException) as mixed_failure:
            async with mixed_manager.transaction():

                async def closed_rejection():
                    raise MQException(MQErrorCodes.CLOSED)

                async def uncertain_publish():
                    try:
                        raise ConnectionError("opaque-broker-host")
                    except ConnectionError as cause:
                        raise MQException(MQErrorCodes.UNKNOWN) from cause

                mixed_manager.after_commit(closed_rejection)
                mixed_manager.after_commit(uncertain_publish)

        leaves = SmsCodeServiceImpl._flatten_exception_leaves(mixed_failure.value.__cause__)
        assert len(leaves) == 2
        assert SmsCodeServiceImpl._is_definite_not_accepted(mixed_failure.value) is False
        assert AuthAdminAuthServiceImpl._is_definite_not_accepted(mixed_failure.value) is False
        assert SmsCodeServiceImpl._is_definite_not_accepted(AfterCommitException()) is False
        assert AuthAdminAuthServiceImpl._is_definite_not_accepted(AfterCommitException()) is False

        capacity_manager, _ = _build_memory_transactions(1)
        mq_service.runtime.database = capacity_manager
        with pytest.raises(AfterCommitException) as capacity_failure:
            async with capacity_manager.transaction():
                await mq_service.publish_after_commit(SimpleNamespace())
        assert SmsCodeServiceImpl._is_definite_not_accepted(capacity_failure.value) is True
        assert AuthAdminAuthServiceImpl._is_definite_not_accepted(capacity_failure.value) is True

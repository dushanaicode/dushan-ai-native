import asyncio

import pytest
from sqlalchemy.exc import DBAPIError

from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.after_commit_exception import AfterCommitException
from framework.starter_database.exception.database_error_translator import DatabaseErrorTranslator
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.session.managed_async_session import ManagedAsyncSession
from framework.starter_database.transaction.commit_action import CommitAction
from framework.starter_security.bizlog.transaction_errors import (
    database_outcome,
    iter_transaction_errors,
)


def _driver_error(*, state=None, code=None):
    original = Exception("opaque-private-driver-detail")
    if state is not None:
        original.sqlstate = state
    if code is not None:
        original.args = (code, original.args[0])
    return DBAPIError("COMMIT", {}, original)


def _flatten_causes(error: BaseException) -> list[BaseException]:
    collected: list[BaseException] = []
    pending = [error]
    while pending:
        current = pending.pop()
        collected.append(current)
        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)
        if current.__cause__ is not None:
            pending.append(current.__cause__)
    return collected


async def test_begin_failure_and_not_ready_report_not_executed(database_case, monkeypatch):
    database, Item, mapper = database_case

    async def fail_begin(_session):
        raise _driver_error(state="08006")

    async def fail_close(_session):
        raise _driver_error(state="08006")

    with monkeypatch.context() as patch:
        patch.setattr(ManagedAsyncSession, "begin", fail_begin)
        patch.setattr(ManagedAsyncSession, "close", fail_close)
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction():
                pytest.fail("begin 失败后不应进入事务体")
    assert failure.value.error_code == DatabaseErrorCodes.CONNECTION_FAILED
    assert failure.value.context["phase"] == "begin"
    assert failure.value.outcome is TransactionOutcome.NOT_EXECUTED
    assert failure.value.context["outcome"] == "not_executed"
    assert not failure.value.committed
    assert not failure.value.retryable
    assert database.get_metrics()["pools"]["primary"]["leases"] == 0
    assert await mapper.count() == 0

    await database.close()
    with pytest.raises(DatabaseException) as closed_failure:
        async with database.transaction():
            pytest.fail("数据库关闭后不应进入事务体")
    assert closed_failure.value.error_code == DatabaseErrorCodes.NOT_READY
    assert closed_failure.value.outcome is TransactionOutcome.NOT_EXECUTED
    assert closed_failure.value.context["outcome"] == "not_executed"


async def test_implicit_flush_failure_keeps_flush_phase_and_rolled_back_outcome(database_case):
    database, Item, mapper = database_case
    existing = await mapper.insert(Item(value="first"))
    with pytest.raises(DatabaseException) as failure:
        async with database.transaction() as session:
            # 不显式调用 flush，由提交前显式 flush 阶段触发唯一冲突。
            session.add(Item(id=existing.id, value="duplicate"))
    assert failure.value.error_code == DatabaseErrorCodes.UNIQUE_VIOLATION
    assert failure.value.context["phase"] == "flush"
    assert failure.value.outcome is TransactionOutcome.ROLLED_BACK
    assert failure.value.context["outcome"] == "rolled_back"
    assert not failure.value.committed
    assert await mapper.count() == 1


async def test_rollback_success_with_close_failure_preserves_rolled_back_outcome(
    database_case, monkeypatch
):
    database, Item, mapper = database_case
    original_close = ManagedAsyncSession.close

    async def fail_close(session):
        await original_close(session)
        raise _driver_error(state="08006")

    existing = await mapper.insert(Item(value="baseline"))
    with monkeypatch.context() as patch:
        patch.setattr(ManagedAsyncSession, "close", fail_close)
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction() as session:
                session.add(Item(id=existing.id, value="dup"))
                await session.flush()
    assert failure.value.error_code == DatabaseErrorCodes.UNIQUE_VIOLATION
    assert failure.value.outcome is TransactionOutcome.ROLLED_BACK
    assert failure.value.context["outcome"] == "rolled_back"
    causes = _flatten_causes(failure.value)
    assert any(
        isinstance(item, DatabaseException) and item.context.get("phase") == "close"
        for item in causes
    )
    assert await mapper.count() == 1


async def test_rollback_failure_after_deadlock_disables_retry_and_marks_unknown(
    database_case, monkeypatch
):
    database, Item, mapper = database_case
    original_rollback = ManagedAsyncSession.rollback

    async def fail_rollback(session):
        await original_rollback(session)
        raise _driver_error(state="08006")

    with monkeypatch.context() as patch:
        patch.setattr(ManagedAsyncSession, "rollback", fail_rollback)
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction():
                await mapper.insert(Item(value="deadlocked"))
                raise DatabaseErrorTranslator.translate(
                    _driver_error(state="40P01"), dialect="postgresql", phase="execute"
                )
    assert failure.value.error_code == DatabaseErrorCodes.DEADLOCK
    assert failure.value.outcome is TransactionOutcome.UNKNOWN
    assert failure.value.context["outcome"] == "unknown"
    assert not failure.value.retryable
    assert not failure.value.committed
    causes = _flatten_causes(failure.value)
    assert any(
        isinstance(item, DatabaseException)
        and item.context.get("phase") == "rollback"
        and item.outcome is TransactionOutcome.UNKNOWN
        for item in causes
    )


@pytest.mark.parametrize(
    ("injected", "expected_code", "expected_category"),
    [
        (_driver_error(state="08006"), DatabaseErrorCodes.CONNECTION_FAILED, "connection"),
        (
            TimeoutError("commit acknowledgement timed out"),
            DatabaseErrorCodes.STATEMENT_TIMEOUT,
            "statement_timeout",
        ),
        (
            ConnectionResetError("peer reset during commit"),
            DatabaseErrorCodes.CONNECTION_FAILED,
            "connection",
        ),
        (RuntimeError("unexpected transport error"), DatabaseErrorCodes.ERROR, "database"),
    ],
)
async def test_commit_failures_report_unknown_outcome_and_never_retry(
    database_case, monkeypatch, injected, expected_code, expected_category
):
    database, Item, mapper = database_case
    commit = ManagedAsyncSession.commit

    async def fail_after_commit(session):
        await commit(session)
        raise injected

    with monkeypatch.context() as patch:
        patch.setattr(ManagedAsyncSession, "commit", fail_after_commit)
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction():
                await mapper.insert(Item(value="committed-before-loss"))
    assert failure.value.error_code == expected_code
    assert failure.value.context["category"] == expected_category
    assert failure.value.context["phase"] == "commit"
    assert failure.value.outcome is TransactionOutcome.UNKNOWN
    assert failure.value.context["outcome"] == "unknown"
    assert not failure.value.retryable
    assert not failure.value.committed
    assert await mapper.count() == 1


async def test_commit_unknown_is_not_masked_by_caller_cancellation(database_case, monkeypatch):
    database, Item, mapper = database_case
    commit = ManagedAsyncSession.commit
    committing = asyncio.Event()
    release = asyncio.Event()

    async def slow_lost_commit(session):
        await commit(session)
        committing.set()
        await release.wait()
        raise _driver_error(state="08006")

    with monkeypatch.context() as patch:
        patch.setattr(ManagedAsyncSession, "commit", slow_lost_commit)

        async def work():
            async with database.transaction():
                await mapper.insert(Item(value="commit-unknown-cancelled"))

        task = asyncio.create_task(work())
        await committing.wait()
        task.cancel("caller cancelled during commit")
        await asyncio.sleep(0)
        release.set()

        with pytest.raises(DatabaseException) as failure:
            await task
    assert failure.value.error_code == DatabaseErrorCodes.CONNECTION_FAILED
    assert failure.value.outcome is TransactionOutcome.UNKNOWN
    assert not failure.value.retryable
    assert not failure.value.committed
    assert any(isinstance(item, asyncio.CancelledError) for item in _flatten_causes(failure.value))
    assert await mapper.count() == 1


async def test_post_commit_close_failure_preserves_committed_outcome_and_runs_callbacks(
    database_case, monkeypatch
):
    database, Item, mapper = database_case
    original_close = ManagedAsyncSession.close
    called = []

    async def fail_close(session):
        await original_close(session)
        raise _driver_error(state="08006")

    with monkeypatch.context() as patch:
        patch.setattr(ManagedAsyncSession, "close", fail_close)
        with pytest.raises(AfterCommitException) as failure:
            async with database.transaction():
                await mapper.insert(Item(value="committed-then-close-fails"))
                database.after_commit(lambda: called.append("ran"))
    assert failure.value.committed is True
    assert failure.value.outcome is TransactionOutcome.COMMITTED
    assert failure.value.context["outcome"] == "committed"
    assert failure.value.context["phase"] == "close"
    assert not failure.value.retryable
    assert called == ["ran"]
    causes = _flatten_causes(failure.value)
    assert any(
        isinstance(item, DatabaseException)
        and not isinstance(item, AfterCommitException)
        and item.context.get("phase") == "close"
        for item in causes
    )
    assert database.get_metrics()["pools"]["primary"]["leases"] == 0
    assert await mapper.count() == 1


async def test_cancellation_after_commit_preserves_committed_outcome(database_case, monkeypatch):
    database, Item, mapper = database_case
    original_close = ManagedAsyncSession.close
    closing = asyncio.Event()
    release = asyncio.Event()

    async def slow_close(session):
        closing.set()
        await release.wait()
        await original_close(session)

    with monkeypatch.context() as patch:
        patch.setattr(ManagedAsyncSession, "close", slow_close)

        async def work():
            async with database.transaction():
                await mapper.insert(Item(value="committed-before-cancel"))

        task = asyncio.create_task(work())
        await closing.wait()
        task.cancel("caller cancelled during post-commit close")
        await asyncio.sleep(0)
        release.set()

        with pytest.raises(AfterCommitException) as failure:
            await task
    assert failure.value.committed is True
    assert failure.value.outcome is TransactionOutcome.COMMITTED
    assert failure.value.context["outcome"] == "committed"
    assert not failure.value.retryable
    assert any(isinstance(item, asyncio.CancelledError) for item in _flatten_causes(failure.value))
    assert await mapper.count() == 1


@pytest.mark.parametrize(
    "signal_error", [SystemExit(7), KeyboardInterrupt(), asyncio.CancelledError()]
)
async def test_optional_after_commit_callback_propagates_exit_signals_and_records_result(
    database_case, signal_error
):
    database, _, _ = database_case

    def callback():
        raise signal_error

    action = CommitAction(callback, f"signal-{type(signal_error).__name__}", required=False)
    with pytest.raises(type(signal_error)):
        await database._transactions._invoke(action)
    recorded = database.get_metrics()["after_commit"][-1]
    assert recorded.name == action.name
    assert recorded.success is False
    assert recorded.error_type == type(signal_error).__name__


async def test_optional_after_commit_callback_still_isolates_ordinary_exceptions(database_case):
    database, _, _ = database_case

    def callback():
        raise ValueError("ordinary failure")

    action = CommitAction(callback, "ordinary-optional", required=False)
    await database._transactions._invoke(action)
    recorded = database.get_metrics()["after_commit"][-1]
    assert recorded.name == "ordinary-optional"
    assert recorded.success is False
    assert recorded.error_type == "ValueError"


async def test_outer_rollback_preserves_inner_requires_new_unknown_outcome(
    database_case, monkeypatch
):
    database, Item, mapper = database_case
    commit = ManagedAsyncSession.commit
    inner_lost = False

    async def fail_first_commit(session):
        nonlocal inner_lost
        await commit(session)
        if not inner_lost:
            inner_lost = True
            raise _driver_error(state="08006")

    with monkeypatch.context() as patch:
        patch.setattr(ManagedAsyncSession, "commit", fail_first_commit)
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction():
                async with database.transaction(propagation="requires_new"):
                    await mapper.insert(Item(value="inner-committed"))
    assert failure.value.error_code == DatabaseErrorCodes.CONNECTION_FAILED
    assert failure.value.context["phase"] == "commit"
    assert failure.value.outcome is TransactionOutcome.UNKNOWN
    assert failure.value.context["outcome"] == "unknown"
    assert not failure.value.retryable
    assert not failure.value.committed
    assert [item.value for item in await mapper.select_list()] == ["inner-committed"]


@pytest.mark.parametrize("inner_mode", ["committed", "unknown"])
async def test_outer_cancellation_does_not_mask_inner_requires_new_irreversible_outcome(
    database_case, monkeypatch, inner_mode
):
    database, Item, mapper = database_case
    original_commit = ManagedAsyncSession.commit
    original_rollback = ManagedAsyncSession.rollback
    original_close = ManagedAsyncSession.close
    rolling_back = asyncio.Event()
    release = asyncio.Event()
    inner_done = False

    async def patched_commit(session):
        nonlocal inner_done
        await original_commit(session)
        if not inner_done and inner_mode == "unknown":
            inner_done = True
            raise _driver_error(state="08006")

    async def patched_close(session):
        nonlocal inner_done
        await original_close(session)
        if not inner_done and inner_mode == "committed":
            inner_done = True
            raise _driver_error(state="08006")

    async def slow_outer_rollback(session):
        if inner_done:
            rolling_back.set()
            await release.wait()
        await original_rollback(session)

    with monkeypatch.context() as patch:
        patch.setattr(ManagedAsyncSession, "commit", patched_commit)
        patch.setattr(ManagedAsyncSession, "close", patched_close)
        patch.setattr(ManagedAsyncSession, "rollback", slow_outer_rollback)

        async def work():
            async with database.transaction():
                async with database.transaction(propagation="requires_new"):
                    await mapper.insert(Item(value=f"inner-{inner_mode}"))

        task = asyncio.create_task(work())
        await rolling_back.wait()
        task.cancel("caller cancelled during outer rollback")
        await asyncio.sleep(0)
        release.set()

        if inner_mode == "committed":
            with pytest.raises(AfterCommitException) as failure:
                await task
            assert failure.value.committed is True
            assert failure.value.outcome is TransactionOutcome.COMMITTED
        else:
            with pytest.raises(DatabaseException) as failure:
                await task
            assert not isinstance(failure.value, AfterCommitException)
            assert failure.value.outcome is TransactionOutcome.UNKNOWN
            assert not failure.value.retryable
    causes = _flatten_causes(failure.value)
    assert any(isinstance(item, asyncio.CancelledError) for item in causes)
    assert [item.value for item in await mapper.select_list()] == [f"inner-{inner_mode}"]


@pytest.mark.parametrize("exit_signal", [SystemExit(9), KeyboardInterrupt()])
async def test_commit_exit_signals_propagate_after_cleanup_instead_of_database_exception(
    database_case, monkeypatch, exit_signal
):
    database, Item, mapper = database_case

    async def raise_signal(_session):
        raise exit_signal

    with monkeypatch.context() as patch:
        patch.setattr(ManagedAsyncSession, "commit", raise_signal)
        with pytest.raises(type(exit_signal)) as caught:
            async with database.transaction():
                await mapper.insert(Item(value="before-exit-signal"))
    assert caught.value is exit_signal
    assert database.get_metrics()["pools"]["primary"]["leases"] == 0
    assert await mapper.count() == 0


async def test_savepoint_implicit_flush_conflict_reports_flush_phase_and_rolled_back(
    database_case,
):
    database, Item, mapper = database_case
    existing = await mapper.insert(Item(value="baseline"))
    discarded: list[str] = []

    # 穿透到外层回滚：归属 flush 阶段且最终结果是已回滚，不能误报 commit/unknown。
    with pytest.raises(DatabaseException) as outer_failure:
        async with database.transaction():
            await mapper.insert(Item(value="outer-rolled-back"))
            async with database.transaction(propagation="nested") as session:
                session.add(Item(id=existing.id, value="dup-in-savepoint"))
                database.after_commit(lambda: discarded.append("inner-sp"))
    assert outer_failure.value.error_code == DatabaseErrorCodes.UNIQUE_VIOLATION
    assert outer_failure.value.context["phase"] == "flush"
    assert outer_failure.value.outcome is TransactionOutcome.ROLLED_BACK
    assert outer_failure.value.context["outcome"] == "rolled_back"
    assert discarded == []
    assert [item.value for item in await mapper.select_list()] == ["baseline"]

    # 在外层内捕获保存点隐式 flush 冲突：保存点回滚并丢弃回调，外层事务仍可正常提交。
    committed_callbacks: list[str] = []
    async with database.transaction():
        await mapper.insert(Item(value="outer-kept"))
        with pytest.raises(DatabaseException) as inner_failure:
            async with database.transaction(propagation="nested") as session:
                session.add(Item(id=existing.id, value="dup-caught"))
                database.after_commit(lambda: committed_callbacks.append("dropped"))
        assert inner_failure.value.error_code == DatabaseErrorCodes.UNIQUE_VIOLATION
        assert inner_failure.value.context["phase"] == "flush"
        assert inner_failure.value.outcome is None
        database.after_commit(lambda: committed_callbacks.append("outer"))
    assert committed_callbacks == ["outer"]
    assert sorted(item.value for item in await mapper.select_list()) == ["baseline", "outer-kept"]


async def test_savepoint_release_failure_marks_outer_rollback_and_never_unknown_on_clean_rollback(
    database_case, monkeypatch
):
    from sqlalchemy.ext.asyncio import AsyncSessionTransaction

    database, Item, mapper = database_case
    original_commit = AsyncSessionTransaction.commit
    injected = False

    async def fail_savepoint_commit(self):
        nonlocal injected
        if self.nested and not injected:
            injected = True
            raise _driver_error(state="40001")
        return await original_commit(self)

    with monkeypatch.context() as patch:
        patch.setattr(AsyncSessionTransaction, "commit", fail_savepoint_commit)
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction():
                await mapper.insert(Item(value="outer-rolled"))
                async with database.transaction(propagation="nested"):
                    await mapper.insert(Item(value="inner-sp"))
    assert failure.value.error_code == DatabaseErrorCodes.SERIALIZATION_FAILURE
    assert failure.value.context["phase"] == "savepoint"
    assert failure.value.outcome is TransactionOutcome.ROLLED_BACK
    assert not failure.value.retryable
    assert await mapper.count() == 0


@pytest.mark.parametrize("mode", ["committed", "caught_unknown", "three_level", "clean"])
async def test_outer_rollback_records_independent_child_outcomes_and_keeps_clean_rollback_retryable(
    database_case, monkeypatch, mode
):
    database, Item, mapper = database_case
    original_commit = ManagedAsyncSession.commit
    injected_unknown = False

    async def fail_inner_commit_once(session):
        nonlocal injected_unknown
        await original_commit(session)
        if mode == "caught_unknown" and not injected_unknown:
            injected_unknown = True
            raise _driver_error(state="08006")

    async with asyncio.timeout(5):
        with monkeypatch.context() as patch:
            patch.setattr(ManagedAsyncSession, "commit", fail_inner_commit_once)
            with pytest.raises(DatabaseException) as failure:
                async with database.transaction():
                    if mode == "committed":
                        async with database.transaction(propagation="requires_new"):
                            await mapper.insert(Item(value="inner-committed"))
                    elif mode == "caught_unknown":
                        try:
                            async with database.transaction(propagation="requires_new"):
                                await mapper.insert(Item(value="inner-unknown"))
                        except DatabaseException as inner_error:
                            assert inner_error.outcome is TransactionOutcome.UNKNOWN
                    elif mode == "three_level":
                        try:
                            async with database.transaction(propagation="requires_new"):
                                async with database.transaction(propagation="requires_new"):
                                    await mapper.insert(Item(value="grandchild-committed"))
                                raise _driver_error(state="40P01")
                        except DatabaseException as middle_error:
                            assert middle_error.outcome is TransactionOutcome.ROLLED_BACK
                            assert middle_error.retryable is False
                    await mapper.insert(Item(value="outer-rolled-back"))
                    raise _driver_error(state="40P01")

    assert failure.value.error_code is DatabaseErrorCodes.DEADLOCK
    assert failure.value.outcome is TransactionOutcome.ROLLED_BACK
    if mode == "clean":
        assert failure.value.retryable is True
        assert failure.value.__cause__ is None
        assert database_outcome(iter_transaction_errors(failure.value)) is (
            TransactionOutcome.ROLLED_BACK
        )
        assert await mapper.count() == 0
    else:
        assert failure.value.retryable is False
        expected_child = (
            TransactionOutcome.UNKNOWN if mode == "caught_unknown" else TransactionOutcome.COMMITTED
        )
        causes = _flatten_causes(failure.value)
        assert any(
            isinstance(item, DatabaseException) and item.outcome is expected_child
            for item in causes
        )
        assert database_outcome(iter_transaction_errors(failure.value)) is (
            TransactionOutcome.UNKNOWN
        )
        assert await mapper.count() == 1


async def test_concurrent_task_requires_new_does_not_pollute_outer_frame(database_case):
    database, Item, mapper = database_case

    async def sibling_requires_new():
        async with database.transaction(propagation="requires_new"):
            await mapper.insert(Item(value="other-task-committed"))

    async with asyncio.timeout(5):
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction():
                other_task = asyncio.create_task(sibling_requires_new())
                await other_task
                await mapper.insert(Item(value="outer-rolled-back"))
                raise _driver_error(state="40P01")

    assert failure.value.error_code is DatabaseErrorCodes.DEADLOCK
    assert failure.value.outcome is TransactionOutcome.ROLLED_BACK
    assert failure.value.retryable is True
    assert failure.value.__cause__ is None
    assert [item.value for item in await mapper.select_list()] == ["other-task-committed"]


@pytest.mark.parametrize("case", ["outer_commit", "inner_commit"])
async def test_post_commit_close_failure_distinguishes_outer_commit_from_inner_commit_outer_rollback(
    database_case, monkeypatch, case
):
    database, Item, mapper = database_case
    original_close = ManagedAsyncSession.close
    failed_once = False

    async def fail_first_close(session):
        nonlocal failed_once
        await original_close(session)
        if not failed_once:
            failed_once = True
            raise _driver_error(state="08006")

    async with asyncio.timeout(5):
        with monkeypatch.context() as patch:
            patch.setattr(ManagedAsyncSession, "close", fail_first_close)
            with pytest.raises(AfterCommitException) as failure:
                async with database.transaction():
                    if case == "inner_commit":
                        async with database.transaction(propagation="requires_new"):
                            await mapper.insert(Item(value="inner-row"))
                    else:
                        await mapper.insert(Item(value="outer-row"))

    assert failure.value.committed is True
    assert failure.value.outcome is TransactionOutcome.COMMITTED
    aggregated = database_outcome(iter_transaction_errors(failure.value))
    if case == "outer_commit":
        assert aggregated is TransactionOutcome.COMMITTED
        assert [item.value for item in await mapper.select_list()] == ["outer-row"]
    else:
        assert aggregated is TransactionOutcome.UNKNOWN
        causes = _flatten_causes(failure.value)
        assert any(
            isinstance(item, DatabaseException) and item.outcome is TransactionOutcome.ROLLED_BACK
            for item in causes
        )
        assert [item.value for item in await mapper.select_list()] == ["inner-row"]

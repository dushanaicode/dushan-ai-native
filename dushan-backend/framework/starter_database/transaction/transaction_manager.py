import asyncio
import inspect
from collections import deque
from contextlib import asynccontextmanager, contextmanager
from contextvars import Context, ContextVar
from typing import Literal

from loguru import logger

from framework.common.utils.cleanup_utils import CleanupUtils
from framework.starter_database.connection.data_source_registry import DataSourceRegistry
from framework.starter_database.context.database_context import DatabaseContext
from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.after_commit_exception import AfterCommitException
from framework.starter_database.exception.database_error_translator import DatabaseErrorTranslator
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.model.model_policy import ModelPolicy
from framework.starter_database.session.managed_async_session import ManagedAsyncSession
from framework.starter_database.transaction.commit_action import CommitAction
from framework.starter_database.transaction.commit_result import CommitResult
from framework.starter_database.transaction.database_operation import DatabaseOperation
from framework.starter_database.transaction.transaction_frame import TransactionFrame


class TransactionManager:
    """单应用事务边界；Session 不能跨任务复用，失败的 REQUIRED 子操作使外层仅可回滚。"""

    def __init__(
        self, registry: DataSourceRegistry, context: DatabaseContext, policy: ModelPolicy
    ) -> None:
        self.registry, self.context, self.policy = registry, context, policy
        self._current: ContextVar[TransactionFrame | None] = ContextVar(
            f"transaction_{id(self)}", default=None
        )
        self.results = deque(maxlen=registry.settings.after_commit_result_limit)
        self._tasks: set[asyncio.Task] = set()
        self.task_runner = None
        self._operation = ContextVar(f"database_operation_admission_{id(self)}", default=None)
        self._operations: set[DatabaseOperation] = set()
        self._idle = asyncio.Event()
        self._idle.set()
        self._draining = False

    def _reserve_operation(self):
        self.registry.require_ready()
        parent = self._operation.get()
        if self._draining and (parent is None or not parent.active):
            raise DatabaseException(error_code=DatabaseErrorCodes.NOT_READY)
        operation = DatabaseOperation()
        self._operations.add(operation)
        self._idle.clear()
        return operation

    def _release_operation(self, operation):
        if operation.active:
            operation.active = False
            self._operations.remove(operation)
            if not self._operations:
                self._idle.set()

    @contextmanager
    def _activate_operation(self, operation):
        token = self._operation.set(operation)
        try:
            yield
        finally:
            self._operation.reset(token)

    @contextmanager
    def _operation_scope(self):
        operation = self._reserve_operation()
        try:
            with self._activate_operation(operation):
                yield
        finally:
            self._release_operation(operation)

    def in_current_operation(self) -> bool:
        operation = self._operation.get()
        return operation is not None and operation.active

    async def drain_operations(self):
        self._draining = True
        await self._idle.wait()

    def cancel_callbacks(self):
        for task in tuple(self._tasks):
            task.cancel("数据库启动未完成，取消待就绪回调")

    def current(self) -> TransactionFrame | None:
        frame = self._current.get()
        if frame is not None and (not frame.active or frame.owner is not asyncio.current_task()):
            raise DatabaseException(error_code=DatabaseErrorCodes.CONTEXT_MISMATCH)
        return frame

    def in_transaction(self) -> bool:
        """仅当当前任务正持有活动受管事务时返回 True，不放宽跨任务所有权检查。"""
        frame = self._current.get()
        return frame is not None and frame.active and frame.owner is asyncio.current_task()

    def _source(self, source):
        execution = self.context.current()
        return (
            source if source is not None else (None if execution is None else execution.datasource)
        )

    @classmethod
    def _has_irreversible_outcome(cls, error: BaseException | None) -> bool:
        if isinstance(error, DatabaseException):
            return error.outcome in {TransactionOutcome.COMMITTED, TransactionOutcome.UNKNOWN}
        if error is not None and DatabaseErrorTranslator.is_unknown_outcome_signal(error):
            return True
        if isinstance(error, BaseExceptionGroup):
            return any(cls._has_irreversible_outcome(item) for item in error.exceptions)
        return False

    @classmethod
    def _preserve_primary(cls, primary: BaseException | None) -> bool:
        """收尾错误不能覆盖主错误或其关联的独立事务终态。"""
        return cls._has_irreversible_outcome(primary) or (
            primary is not None and cls._has_irreversible_outcome(primary.__cause__)
        )

    @classmethod
    def _direct_database_outcomes(cls, error: BaseException | None) -> set[TransactionOutcome]:
        if isinstance(error, DatabaseException):
            return {error.outcome} if isinstance(error.outcome, TransactionOutcome) else set()
        if isinstance(error, BaseExceptionGroup):
            outcomes: set[TransactionOutcome] = set()
            for item in error.exceptions:
                outcomes.update(cls._direct_database_outcomes(item))
            return outcomes
        return set()

    @classmethod
    def _irreversible_database_outcomes(
        cls, error: BaseException | None
    ) -> set[TransactionOutcome]:
        outcomes: set[TransactionOutcome] = set()
        visited: set[int] = set()
        pending: list[BaseException | None] = [error]
        while pending:
            current = pending.pop()
            if current is None or id(current) in visited:
                continue
            visited.add(id(current))
            if isinstance(current, DatabaseException) and current.outcome in {
                TransactionOutcome.COMMITTED,
                TransactionOutcome.UNKNOWN,
            }:
                outcomes.add(current.outcome)
            if isinstance(current, BaseExceptionGroup):
                pending.extend(current.exceptions)
            pending.extend((current.__cause__, current.__context__))
        return outcomes

    @classmethod
    def _disable_retryable(cls, error: BaseException) -> None:
        if isinstance(error, DatabaseException):
            error.retryable = False
            return
        if isinstance(error, BaseExceptionGroup):
            for item in error.exceptions:
                cls._disable_retryable(item)

    @classmethod
    def _mark_outcome_unknown(cls, error: BaseException) -> None:
        if isinstance(error, DatabaseException):
            if error.outcome is not TransactionOutcome.COMMITTED:
                error.set_outcome(TransactionOutcome.UNKNOWN)
                error.retryable = False
            return
        if isinstance(error, BaseExceptionGroup):
            for item in error.exceptions:
                cls._mark_outcome_unknown(item)

    def _session(self, entry, *, readonly):
        return ManagedAsyncSession(
            bind=entry.engine,
            expire_on_commit=False,
            close_resets_only=False,
            database_policy=self.policy,
            readonly=readonly,
            execution=self.context.current(),
            statement_timeout_seconds=entry.statement_timeout_seconds,
            cleanup_timeout_seconds=entry.cleanup_timeout_seconds,
        )

    @asynccontextmanager
    async def transaction(
        self,
        *,
        source=None,
        propagation: Literal["required", "requires_new", "nested"] = "required",
    ):
        try:
            with self._operation_scope(), DatabaseErrorTranslator.boundary():
                async with self._transaction(source=source, propagation=propagation) as session:
                    yield session
        except DatabaseException as error:
            if error.outcome is None and error.error_code is DatabaseErrorCodes.NOT_READY:
                error.set_outcome(TransactionOutcome.NOT_EXECUTED)
            raise

    @asynccontextmanager
    async def _transaction(self, *, source, propagation):
        if propagation not in {"required", "requires_new", "nested"}:
            raise ValueError("未知事务传播策略")
        parent_frame = None
        if propagation == "requires_new":
            outer = self._current.get()
            if outer is not None and outer.active and outer.owner is asyncio.current_task():
                parent_frame = outer
                if source is None:
                    source = outer.source
            current = None
        else:
            current = self.current()
        source = self._source(source)
        if current is not None:
            if source is not None and source != current.source:
                raise ValueError("当前事务不能切换数据源；独立事务请显式使用 requires_new")
            if propagation == "nested":
                async with self._savepoint(current) as session:
                    yield session
            else:
                try:
                    yield current.session
                except BaseException:
                    current.rollback_only = True
                    raise
            return
        try:
            entry = self.registry.acquire(readonly=False, source=source)
        except DatabaseException as error:
            if error.outcome is None:
                error.set_outcome(TransactionOutcome.NOT_EXECUTED)
            raise
        try:
            session = self._session(entry, readonly=False)
        except BaseException as error:
            entry.release()
            if isinstance(error, DatabaseException) and error.outcome is None:
                error.set_outcome(TransactionOutcome.NOT_EXECUTED)
            raise
        frame = TransactionFrame(session, entry.source.name, asyncio.current_task())
        token = self._current.set(frame)
        primary = None
        committed = False
        begun = False
        outcome: TransactionOutcome | None = None
        phase = "begin"
        try:
            try:
                async with asyncio.timeout(entry.statement_timeout_seconds):
                    await session.begin()
            except TimeoutError:
                session._timed_out = True
                raise DatabaseErrorTranslator.translate_timeout(
                    dialect=entry.engine.dialect, phase="begin"
                ) from None
            begun = True
            phase = "execute"
            if entry.source.role == "primary":
                self.context.mark_written()
            yield session
        except BaseException as error:
            primary = DatabaseErrorTranslator.translate(
                error, dialect=entry.engine.dialect, phase=phase
            )
            if not begun and isinstance(primary, DatabaseException) and primary.outcome is None:
                primary.set_outcome(TransactionOutcome.NOT_EXECUTED)
        finally:
            frame.active = False
            self._current.reset(token)
            if primary is None and session._timed_out:
                primary = DatabaseErrorTranslator.translate_timeout(
                    dialect=entry.engine.dialect, phase="execute"
                )
            if primary is None and frame.rollback_only:
                primary = DatabaseException(error_code=DatabaseErrorCodes.ROLLBACK_ONLY)
            if not begun:
                outcome = TransactionOutcome.NOT_EXECUTED

            async def finish():
                nonlocal committed, outcome, primary
                errors = []
                with session.sync_session.boundary():
                    if begun:
                        if primary is None:
                            try:
                                await session.flush()
                            except BaseException as error:
                                primary = DatabaseErrorTranslator.translate(
                                    error, dialect=entry.engine.dialect, phase="flush"
                                )
                        if primary is None:
                            try:
                                async with asyncio.timeout(entry.statement_timeout_seconds):
                                    await session.commit()
                                committed = True
                                outcome = TransactionOutcome.COMMITTED
                            except BaseException as error:
                                outcome = TransactionOutcome.UNKNOWN
                                if isinstance(error, TimeoutError):
                                    session._timed_out = True
                                primary = (
                                    DatabaseErrorTranslator.translate(
                                        error, dialect=entry.engine.dialect, phase="commit"
                                    )
                                    if DatabaseErrorTranslator.contains_exit_signal(error)
                                    else DatabaseErrorTranslator.translate_commit_failure(
                                        error, dialect=entry.engine.dialect
                                    )
                                )
                                if not session._timed_out:
                                    try:
                                        async with asyncio.timeout(entry.cleanup_timeout_seconds):
                                            await session.rollback()
                                    except BaseException as rollback_error:
                                        if isinstance(rollback_error, TimeoutError):
                                            session._timed_out = True
                                            errors.append(
                                                DatabaseErrorTranslator.translate_timeout(
                                                    dialect=entry.engine.dialect, phase="rollback"
                                                )
                                            )
                                        else:
                                            errors.append(
                                                DatabaseErrorTranslator.translate(
                                                    rollback_error,
                                                    dialect=entry.engine.dialect,
                                                    phase="rollback",
                                                )
                                            )
                        elif not session._timed_out:
                            try:
                                async with asyncio.timeout(entry.cleanup_timeout_seconds):
                                    await session.rollback()
                                outcome = TransactionOutcome.ROLLED_BACK
                            except BaseException as error:
                                outcome = TransactionOutcome.UNKNOWN
                                if isinstance(error, TimeoutError):
                                    session._timed_out = True
                                    errors.append(
                                        DatabaseErrorTranslator.translate_timeout(
                                            dialect=entry.engine.dialect, phase="rollback"
                                        )
                                    )
                                else:
                                    errors.append(
                                        DatabaseErrorTranslator.translate(
                                            error, dialect=entry.engine.dialect, phase="rollback"
                                        )
                                    )
                    timed_out_before_commit = (
                        begun and not committed and outcome is None and session._timed_out
                    )
                    try:
                        await self._close_session(session, entry)
                        if timed_out_before_commit:
                            outcome = TransactionOutcome.ROLLED_BACK
                    except BaseException as error:
                        translated = DatabaseErrorTranslator.translate(
                            error, dialect=entry.engine.dialect, phase="close"
                        )
                        if timed_out_before_commit:
                            outcome = TransactionOutcome.UNKNOWN
                            self._mark_outcome_unknown(translated)
                            if not self._has_irreversible_outcome(
                                translated
                            ) and not DatabaseErrorTranslator.contains_exit_signal(translated):
                                category = (
                                    "connection" if isinstance(translated, OSError) else "database"
                                )
                                unknown_error = DatabaseException(
                                    error_code=(
                                        DatabaseErrorCodes.CONNECTION_FAILED
                                        if category == "connection"
                                        else DatabaseErrorCodes.ERROR
                                    ),
                                    context={
                                        "category": category,
                                        "phase": "close",
                                        "dialect": entry.engine.dialect.name,
                                    },
                                )
                                unknown_error.set_outcome(TransactionOutcome.UNKNOWN)
                                unknown_error.__cause__ = translated
                                translated = unknown_error
                        errors.append(translated)
                if (
                    isinstance(primary, DatabaseException)
                    and not self._has_irreversible_outcome(primary)
                    and outcome is not None
                ):
                    primary.set_outcome(outcome)
                CleanupUtils.raise_collected_cleanup_errors("事务终结失败", errors)

            finish_error, finish_cancel = await CleanupUtils.run_cancellation_safe_cleanup(
                finish, "数据库事务终结"
            )
            errors = [] if finish_error is None else [finish_error]
            cancellation = finish_cancel
            if (
                parent_frame is not None
                and parent_frame.active
                and parent_frame.owner is asyncio.current_task()
            ):
                parent_frame.child_outcomes.update(frame.child_outcomes)
                if outcome in {TransactionOutcome.COMMITTED, TransactionOutcome.UNKNOWN}:
                    parent_frame.child_outcomes.add(outcome)
                elif not committed:
                    parent_frame.child_outcomes.update(
                        self._irreversible_database_outcomes(primary)
                    )
            callback_error = None
            callback_cancel = None
            if committed:
                stick_primary = entry.source.role == "primary"
                callback_error, callback_cancel = await CleanupUtils.run_cancellation_safe_cleanup(
                    lambda: self._after_commit(frame.callbacks, written=stick_primary),
                    "数据库提交后动作",
                )
                if cancellation is None:
                    cancellation = callback_cancel
                if callback_error is not None:
                    errors.append(callback_error)
            if committed:
                if errors or cancellation is not None:
                    failure_phase = (
                        "close"
                        if finish_error is not None
                        else "after_commit"
                        if callback_error is not None or callback_cancel is not None
                        else "commit"
                    )
                    after_commit = AfterCommitException(context={"phase": failure_phase})
                    related = list(errors)
                    if TransactionOutcome.UNKNOWN in frame.child_outcomes:
                        related.append(DatabaseException().set_outcome(TransactionOutcome.UNKNOWN))
                    if cancellation is not None:
                        related.append(cancellation)
                    raise after_commit from BaseExceptionGroup("数据库事务失败", related)
                return
            irreversible_primary = self._preserve_primary(primary)
            has_child_irreversible = bool(frame.child_outcomes)
            if (
                (
                    outcome is TransactionOutcome.UNKNOWN
                    or irreversible_primary
                    or has_child_irreversible
                )
                and primary is not None
                and not DatabaseErrorTranslator.contains_exit_signal(primary)
            ):
                if isinstance(primary, DatabaseException):
                    if outcome is TransactionOutcome.UNKNOWN and not irreversible_primary:
                        primary.set_outcome(TransactionOutcome.UNKNOWN)
                    if has_child_irreversible:
                        primary.retryable = False
                elif isinstance(primary, BaseExceptionGroup) and has_child_irreversible:
                    self._disable_retryable(primary)
                related = list(errors)
                existing_outcomes = self._direct_database_outcomes(primary)
                for item in errors:
                    existing_outcomes.update(self._direct_database_outcomes(item))
                if (
                    outcome in {TransactionOutcome.ROLLED_BACK, TransactionOutcome.UNKNOWN}
                    and outcome not in existing_outcomes
                ):
                    related.append(DatabaseException().set_outcome(outcome))
                    existing_outcomes.add(outcome)
                for child_outcome in (TransactionOutcome.UNKNOWN, TransactionOutcome.COMMITTED):
                    if (
                        child_outcome in frame.child_outcomes
                        and child_outcome not in existing_outcomes
                    ):
                        related.append(DatabaseException().set_outcome(child_outcome))
                if cancellation is not None:
                    related.append(cancellation)
                if related:
                    if primary.__cause__ is not None and primary.__cause__ not in related:
                        related.insert(0, primary.__cause__)
                    raise primary from BaseExceptionGroup("数据库事务失败", related)
                raise primary
            CleanupUtils.raise_collected_cleanup_errors(
                "数据库事务失败", errors, primary_error=primary, caller_cancellation=cancellation
            )

    @asynccontextmanager
    async def _savepoint(self, frame):
        dialect = frame.session.sync_session._engine_bind.dialect
        with DatabaseErrorTranslator.boundary(dialect=dialect, phase="savepoint"):
            try:
                async with asyncio.timeout(frame.session._statement_timeout_seconds):
                    savepoint = await frame.session.begin_nested()
            except TimeoutError:
                frame.session._timed_out = True
                frame.rollback_only = True
                raise DatabaseErrorTranslator.translate_timeout(
                    dialect=dialect, phase="savepoint"
                ) from None
        callback_index = len(frame.callbacks)
        primary = None
        try:
            yield frame.session
        except BaseException as error:
            primary = DatabaseErrorTranslator.translate(error, dialect=dialect, phase="execute")
        finally:

            async def finish():
                nonlocal primary
                with frame.session.sync_session.boundary():
                    if primary is None and frame.session._timed_out:
                        primary = DatabaseErrorTranslator.translate_timeout(
                            dialect=dialect, phase="execute"
                        )
                    if primary is None:
                        try:
                            await frame.session.flush()
                        except BaseException as error:
                            primary = DatabaseErrorTranslator.translate(
                                error, dialect=dialect, phase="flush"
                            )
                    if primary is None:
                        try:
                            async with asyncio.timeout(frame.session._statement_timeout_seconds):
                                await savepoint.commit()
                        except TimeoutError:
                            del frame.callbacks[callback_index:]
                            frame.session._timed_out = True
                            frame.rollback_only = True
                            primary = DatabaseErrorTranslator.translate_timeout(
                                dialect=dialect, phase="savepoint"
                            )
                        except BaseException as error:
                            del frame.callbacks[callback_index:]
                            frame.rollback_only = True
                            primary = DatabaseErrorTranslator.translate(
                                error, dialect=dialect, phase="savepoint"
                            )
                    else:
                        del frame.callbacks[callback_index:]
                        if frame.session._timed_out:
                            frame.rollback_only = True
                        else:
                            with DatabaseErrorTranslator.boundary(
                                dialect=dialect, phase="savepoint"
                            ):
                                try:
                                    async with asyncio.timeout(
                                        frame.session._cleanup_timeout_seconds
                                    ):
                                        await savepoint.rollback()
                                except TimeoutError:
                                    frame.session._timed_out = True
                                    frame.rollback_only = True
                                    raise DatabaseErrorTranslator.translate_timeout(
                                        dialect=dialect, phase="savepoint"
                                    ) from None

            error, cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
                finish, "数据库保存点终结"
            )
            if error is not None:
                frame.rollback_only = True
            if self._preserve_primary(primary):
                related = [] if error is None else [error]
                if cancellation is not None:
                    related.append(cancellation)
                if related:
                    if primary.__cause__ is not None and primary.__cause__ not in related:
                        related.insert(0, primary.__cause__)
                    raise primary from BaseExceptionGroup("保存点失败", related)
                raise primary
            CleanupUtils.raise_collected_cleanup_errors(
                "保存点失败",
                [] if error is None else [error],
                primary_error=primary,
                caller_cancellation=cancellation,
            )

    @asynccontextmanager
    async def read_session(self, *, source=None, force_primary=False):
        with self._operation_scope(), DatabaseErrorTranslator.boundary():
            async with self._read_session(source=source, force_primary=force_primary) as session:
                yield session

    @asynccontextmanager
    async def _read_session(self, *, source, force_primary):
        source = self._source(source)
        frame = self.current()
        if frame is not None:
            if source is not None and source != frame.source:
                raise ValueError("事务内读取必须使用当前事务的数据源")
            try:
                yield frame.session
            except BaseException:
                frame.rollback_only = True
                raise
            return
        execution = self.context.current()
        use_replica = not force_primary and (
            source is not None or not (execution is not None and execution.written)
        )
        entry = self.registry.acquire(readonly=use_replica, source=source)
        try:
            session = self._session(entry, readonly=True)
        except BaseException:
            entry.release()
            raise
        primary = None
        try:
            yield session
        except BaseException as error:
            primary = DatabaseErrorTranslator.translate(error, dialect=entry.engine.dialect)
        finally:
            error, cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
                lambda: self._close_session(session, entry), "数据库读取会话关闭"
            )
            CleanupUtils.raise_collected_cleanup_errors(
                "读取会话失败",
                [] if error is None else [error],
                primary_error=primary,
                caller_cancellation=cancellation,
            )

    @staticmethod
    async def _close_session(session, entry):
        errors = []
        try:
            with session.sync_session.boundary():
                if session._timed_out:
                    try:
                        async with asyncio.timeout(entry.cleanup_timeout_seconds):
                            await session.invalidate()
                    except TimeoutError:
                        errors.append(
                            DatabaseErrorTranslator.translate_timeout(
                                dialect=entry.engine.dialect, phase="close"
                            )
                        )
                    except BaseException as invalidation_error:
                        errors.append(
                            DatabaseErrorTranslator.translate(
                                invalidation_error, dialect=entry.engine.dialect, phase="close"
                            )
                        )
                else:
                    try:
                        async with asyncio.timeout(entry.cleanup_timeout_seconds):
                            await session.close()
                    except BaseException as error:
                        errors.append(
                            DatabaseErrorTranslator.translate_timeout(
                                dialect=entry.engine.dialect, phase="close"
                            )
                            if isinstance(error, TimeoutError)
                            else DatabaseErrorTranslator.translate(
                                error, dialect=entry.engine.dialect, phase="close"
                            )
                        )
                    if errors:
                        try:
                            async with asyncio.timeout(entry.cleanup_timeout_seconds):
                                await session.invalidate()
                        except TimeoutError:
                            errors.append(
                                DatabaseErrorTranslator.translate_timeout(
                                    dialect=entry.engine.dialect, phase="close"
                                )
                            )
                        except BaseException as invalidation_error:
                            errors.append(
                                DatabaseErrorTranslator.translate(
                                    invalidation_error,
                                    dialect=entry.engine.dialect,
                                    phase="close",
                                )
                            )
        finally:
            session.sync_session.active = False
            entry.release()
        CleanupUtils.raise_collected_cleanup_errors("Session 关闭失败", errors)

    def after_commit(self, callback, *, required=True, name=None) -> None:
        """关键动作只允许登记在事务内；普通动作在无事务时直接派发。"""
        if (
            not callable(callback)
            or inspect.isgeneratorfunction(callback)
            or inspect.isasyncgenfunction(callback)
        ):
            raise TypeError("提交后动作必须是普通或异步可调用对象，不能是生成器")
        action = CommitAction(
            callback,
            getattr(callback, "__qualname__", type(callback).__qualname__)
            if name is None
            else name,
            required,
        )
        frame = self.current()
        if frame is None:
            if required:
                raise DatabaseException(error_code=DatabaseErrorCodes.TRANSACTION_REQUIRED)
            self._schedule(action, written=False)
        else:
            frame.callbacks.append(action)

    async def _after_commit(self, actions, *, written: bool = False) -> None:
        errors = []
        for action in actions:
            try:
                if action.required:
                    await self._invoke(action, written=written)
                else:
                    self._schedule(action, written=written)
            except BaseException as error:
                errors.append(DatabaseErrorTranslator.translate(error, phase="after_commit"))
        CleanupUtils.raise_collected_cleanup_errors("数据已提交，但后置动作失败", errors)

    def _schedule(self, action, *, written: bool = False):
        operation = self._reserve_operation()
        try:
            task = (
                self.task_runner.create_task(
                    self._invoke_reserved,
                    action,
                    operation,
                    written,
                    name=f"database-after-commit:{action.name}",
                    continuation=True,
                )
                if self.task_runner is not None
                else asyncio.create_task(
                    self._invoke_reserved(action, operation, written),
                    context=Context(),
                    name=f"database-after-commit:{action.name}",
                )
            )
        except BaseException:
            self._release_operation(operation)
            raise
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(lambda _: self._release_operation(operation))

    async def _invoke_reserved(self, action, operation, written: bool):
        try:
            with self._activate_operation(operation):
                await self._invoke(action, written=written)
        finally:
            self._release_operation(operation)

    async def _invoke(self, action, *, written: bool = False):
        token = self._current.set(None)
        try:
            with self.context.scope(written=written):
                result = action.callback()
                if inspect.isgenerator(result):
                    result.close()
                    raise TypeError("提交后动作不能返回生成器")
                if inspect.isasyncgen(result):
                    await result.aclose()
                    raise TypeError("提交后动作不能返回异步生成器")
                if inspect.isawaitable(result):
                    await result
        except Exception as error:
            self.results.append(CommitResult(action.name, False, type(error).__name__))
            if action.required:
                raise
            logger.warning("数据库提交后动作失败：{}，{}", action.name, type(error).__name__)
        except BaseException as error:
            self.results.append(CommitResult(action.name, False, type(error).__name__))
            raise
        else:
            self.results.append(CommitResult(action.name, True))
        finally:
            self._current.reset(token)

    async def drain_callbacks(self):
        while self._tasks:
            tasks = tuple(self._tasks)
            await asyncio.gather(*tasks, return_exceptions=True)
            # 全部任务已完成时 gather 可同步返回，不能依赖尚未调度的 done 回调清空集合。
            self._tasks.difference_update(tasks)

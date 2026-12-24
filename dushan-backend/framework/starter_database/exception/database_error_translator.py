import asyncio
import inspect
import re
from contextlib import contextmanager

from sqlalchemy import event
from sqlalchemy.exc import (
    ArgumentError,
    CompileError,
    DBAPIError,
    IntegrityError,
    InvalidRequestError,
    ProgrammingError,
    SQLAlchemyError,
)
from sqlalchemy.exc import (
    TimeoutError as PoolTimeoutError,
)

from framework.common.exception.exceptions.base_business_exception import BaseBusinessException
from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.after_commit_exception import AfterCommitException
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome


class DatabaseErrorTranslator:
    """只按异常类型、SQLSTATE 和厂商数字码分类；绝不解析驱动消息或自动重试。"""

    _STATES = {
        "23505": "unique",
        "23503": "foreign_key",
        "23502": "not_null",
        "23514": "check",
        "40001": "serialization",
        "40P01": "deadlock",
        "57014": "statement_cancelled",
        "HYT00": "statement_timeout",
        "HYT01": "statement_timeout",
    }
    _MYSQL = {
        1022: "unique",
        1062: "unique",
        1451: "foreign_key",
        1452: "foreign_key",
        1048: "not_null",
        1364: "not_null",
        3819: "check",
        4025: "check",
        1213: "deadlock",
        1205: "statement_timeout",
        3024: "statement_timeout",
        1064: "programming",
        1054: "programming",
        1146: "programming",
        1040: "connection",
        2002: "connection",
        2003: "connection",
        2005: "connection",
        1045: "connection",
        2006: "connection",
        2013: "connection",
    }
    _SQLITE = {1555: "unique", 2067: "unique", 787: "foreign_key", 1299: "not_null", 275: "check"}
    _DM = {
        -6602: "unique",
        -6603: "foreign_key",
        -6607: "foreign_key",
        -6604: "check",
        -6606: "not_null",
        -2007: "programming",
        -2106: "programming",
        -6407: "statement_timeout",
        -6012: "connection",
    }
    _DIALECTS = {"mysql", "postgresql", "sqlite", "oceanbase", "opengauss", "kingbase", "dm"}
    _PHASES = {
        "execute",
        "flush",
        "begin",
        "commit",
        "rollback",
        "savepoint",
        "close",
        "connect",
        "migration",
        "after_commit",
    }
    _DRIVERS = {
        "sqlite3",
        "aiosqlite",
        "pymysql",
        "aiomysql",
        "asyncpg",
        "psycopg",
        "psycopg2",
        "dmPython",
        "dmAsync",
    }

    @classmethod
    def _normalize_dialect(cls, dialect) -> str | None:
        if dialect is None:
            return None
        name = dialect if isinstance(dialect, str) else dialect.name
        return name if name in cls._DIALECTS else None

    @classmethod
    def is_unknown_outcome_signal(cls, error: BaseException) -> bool:
        """通过无依赖协议识别非数据库未知结果信号，不引入对上游组件的反向依赖。"""
        return getattr(error, "irreversible_outcome", False) is True

    @classmethod
    def _safe_signal_copy(cls, error: BaseException) -> BaseException:
        project = getattr(error, "__safe_diagnostic__", None)
        if callable(project):
            return project()
        return Exception(type(error).__name__)

    @classmethod
    def _safe_business_copy(cls, error: BaseBusinessException) -> BaseBusinessException:
        project = getattr(error, "__safe_diagnostic__", None)
        if callable(project):
            return project()
        parameters = inspect.signature(type(error).__init__).parameters
        msg_param = parameters.get("msg")
        if msg_param is not None and msg_param.default is inspect.Parameter.empty:
            return type(error)(error.error_code, error.error_code.description)
        return type(error)(error.error_code)

    @classmethod
    def _safe_cleanup_leaf(cls, error: BaseException) -> BaseException:
        if isinstance(error, TimeoutError):
            return TimeoutError()
        if isinstance(error, ConnectionError):
            return ConnectionError()
        if isinstance(error, SQLAlchemyError) or cls._is_driver_error(error):
            return cls.translate(error, phase="after_commit")
        return Exception(type(error).__name__)

    @classmethod
    def _retain_transaction_outcomes(cls, source: BaseException, target: BaseException) -> None:
        """截断驱动链前提取独立事务结果、受控业务异常与未知信号，不修改原异常对象。"""
        cleanup_group = isinstance(source, DatabaseException) and isinstance(
            source.__cause__, BaseExceptionGroup
        )
        cleanup_cause = cleanup_group or isinstance(source, AfterCommitException)
        visited = {id(source)}
        related: list[BaseException] = []
        irreversible_db: set[tuple[TransactionOutcome, bool, bool]] = set()
        irreversible_signals: set[type[BaseException] | tuple[type[BaseException], int]] = set()
        has_irreversible = False

        def record_db(current: DatabaseException, *, cleanup: bool) -> None:
            nonlocal has_irreversible
            if cleanup and current.context.get("phase") in (
                "close",
                "rollback",
                "after_commit",
            ):
                evidence = current.__safe_diagnostic__()
            elif isinstance(current.outcome, TransactionOutcome):
                evidence = DatabaseException().set_outcome(current.outcome)
                evidence.committed = current.committed
                evidence.retryable = current.retryable
            else:
                evidence = DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)
            if evidence.outcome in (TransactionOutcome.UNKNOWN, TransactionOutcome.COMMITTED):
                has_irreversible = True
                # 重抛时原驱动上下文和已脱敏的原因可能指向同一终态。
                result = (evidence.outcome, evidence.committed, evidence.retryable)
                if result in irreversible_db:
                    return
                irreversible_db.add(result)
            related.append(evidence)

        def collect(current: BaseException | None, *, cleanup: bool) -> None:
            nonlocal has_irreversible
            if current is None or id(current) in visited:
                return
            visited.add(id(current))

            if isinstance(current, BaseExceptionGroup):
                for item in current.exceptions:
                    collect(item, cleanup=cleanup)
                collect(current.__cause__, cleanup=False)
                collect(current.__context__, cleanup=False)
                return

            if isinstance(current, DBAPIError):
                if cleanup and isinstance(source, AfterCommitException):
                    related.append(
                        cls.translate(current, phase="after_commit").__safe_diagnostic__()
                    )
                collect(current.orig, cleanup=False)
                collect(current.__cause__, cleanup=False)
                collect(current.__context__, cleanup=False)
                return

            if isinstance(current, DatabaseException):
                record_db(current, cleanup=cleanup)
                collect(current.__cause__, cleanup=False)
                collect(current.__context__, cleanup=False)
                return

            if cls.is_unknown_outcome_signal(current):
                has_irreversible = True
                safe_copy = (
                    cls._safe_business_copy(current)
                    if isinstance(current, BaseBusinessException)
                    else cls._safe_signal_copy(current)
                )
                if cleanup:
                    related.append(safe_copy)
                else:
                    signal_key: type[BaseException] | tuple[type[BaseException], int] = (
                        (type(current), current.error_code.code)
                        if isinstance(current, BaseBusinessException)
                        else type(current)
                    )
                    if signal_key not in irreversible_signals:
                        irreversible_signals.add(signal_key)
                        related.append(safe_copy)
                collect(current.__cause__, cleanup=False)
                collect(current.__context__, cleanup=False)
                return

            if cleanup and isinstance(current, asyncio.CancelledError):
                # 取消可能经隐式上下文指回原错误，只保留控制信号。
                related.append(asyncio.CancelledError())
                collect(current.__cause__, cleanup=False)
                collect(current.__context__, cleanup=False)
                return

            if cleanup and isinstance(current, BaseBusinessException):
                related.append(cls._safe_business_copy(current))
                collect(current.__cause__, cleanup=False)
                collect(current.__context__, cleanup=False)
                return

            if (
                cleanup
                and isinstance(source, AfterCommitException)
                and isinstance(current, (TimeoutError, ConnectionError))
            ):
                related.append(cls._safe_cleanup_leaf(current))
                collect(current.__cause__, cleanup=False)
                collect(current.__context__, cleanup=False)
                return

            if (
                cleanup
                and current.__cause__ is None
                and current.__context__ is None
                and not isinstance(current, SQLAlchemyError)
                and not cls._is_driver_error(current)
            ):
                related.append(current)
                return

            before = len(related)
            collect(current.__cause__, cleanup=False)
            collect(current.__context__, cleanup=False)
            if cleanup and len(related) == before:
                related.append(cls._safe_cleanup_leaf(current))

        collect(source.__cause__, cleanup=cleanup_cause)
        collect(source.__context__, cleanup=False)
        if isinstance(source, DBAPIError):
            collect(source.orig, cleanup=False)

        if isinstance(source, BaseExceptionGroup):
            if not related:
                return
            if target is not source and target.__cause__ is not None:
                related.insert(0, target.__cause__)
        if has_irreversible and isinstance(target, DatabaseException):
            target.retryable = False
        if not related:
            target.__cause__ = None
        elif len(related) == 1 and not cleanup_group:
            target.__cause__ = related[0]
        else:
            target.__cause__ = BaseExceptionGroup("关联事务结果", related)
        target.__context__ = None
        target.__suppress_context__ = True

    @classmethod
    def translate(cls, error: BaseException, *, dialect=None, phase="execute") -> BaseException:
        """返回安全数据库异常；非数据库异常（含取消）保持原样，异常组逐叶处理。"""
        if not isinstance(error, BaseException):
            raise TypeError("数据库异常翻译只接受 BaseException 实例")
        if not isinstance(phase, str) or phase not in cls._PHASES:
            raise ValueError(f"未登记的数据库阶段：{phase!r}") from error
        if isinstance(error, DatabaseException):
            if (
                isinstance(error, AfterCommitException)
                or error.outcome is TransactionOutcome.COMMITTED
            ):
                error.set_outcome(TransactionOutcome.COMMITTED)
                if "phase" not in error.context and phase != "execute":
                    error.context["phase"] = phase
            elif phase in {
                "commit",
                "rollback",
                "savepoint",
                "close",
                "migration",
                "after_commit",
            }:
                error.context["phase"] = phase
                error.retryable = False
                if phase in {"commit", "rollback"}:
                    error.set_outcome(TransactionOutcome.UNKNOWN)
            elif phase in {"begin", "connect"} and error.outcome is None:
                error.context["phase"] = phase
                error.set_outcome(TransactionOutcome.NOT_EXECUTED)
            cls._retain_transaction_outcomes(error, error)
            return error
        if isinstance(error, BaseExceptionGroup):
            children = [
                cls.translate(item, dialect=dialect, phase=phase) for item in error.exceptions
            ]
            group = error
            if any(child is not original for child, original in zip(children, error.exceptions)):
                group = error.derive(children)
            cls._retain_transaction_outcomes(error, group)
            return group
        if not isinstance(error, SQLAlchemyError) and not cls._is_driver_error(error):
            return error
        name = cls._normalize_dialect(dialect)
        original = error.orig if isinstance(error, DBAPIError) else error
        state, code = cls._codes(original)
        vendor_codes = (
            cls._MYSQL
            if name in {"mysql", "oceanbase"}
            else cls._SQLITE
            if name == "sqlite"
            else cls._DM
            if name == "dm"
            else {}
        )
        category = vendor_codes.get(code) or cls._STATES.get(state)
        if category is None and state is not None:
            category = {
                "23": "integrity",
                "42": "programming",
                "08": "connection",
                "28": "connection",
                "22": "data",
            }.get(state[:2])
        if category is None:
            if isinstance(error, PoolTimeoutError):
                category = "pool_timeout"
            elif isinstance(error, IntegrityError):
                category = "integrity"
            elif isinstance(
                error, (ProgrammingError, CompileError, ArgumentError, InvalidRequestError)
            ):
                category = "programming"
            elif isinstance(error, DBAPIError) and error.connection_invalidated:
                category = "connection"
            else:
                category = "database"
        context = {"category": category, "phase": phase}
        if name is not None:
            context["dialect"] = name
        if state is not None:
            context["sqlstate"] = state
        if code is not None:
            context["vendor_code"] = code
        safe = DatabaseException(error_code=cls._error_code(category), context=context)
        safe.retryable = category in {"deadlock", "serialization"} and phase in {
            "execute",
            "flush",
            "begin",
        }
        if phase in {"begin", "connect"}:
            safe.set_outcome(TransactionOutcome.NOT_EXECUTED)
        elif phase in {"commit", "rollback"}:
            safe.set_outcome(TransactionOutcome.UNKNOWN)
        cls._retain_transaction_outcomes(error, safe)
        return safe

    @classmethod
    def translate_timeout(cls, *, dialect=None, phase: str = "execute") -> DatabaseException:
        """在明确的数据库超时边界生成安全超时异常，绝不改变非数据库超时。"""
        if not isinstance(phase, str) or phase not in cls._PHASES:
            raise ValueError(f"未登记的数据库阶段：{phase!r}")
        category = "connection" if phase == "connect" else "statement_timeout"
        context = {"category": category, "phase": phase}
        name = cls._normalize_dialect(dialect)
        if name is not None:
            context["dialect"] = name
        safe = DatabaseException(error_code=cls._error_code(category), context=context)
        safe.retryable = False
        if phase in {"begin", "connect"}:
            safe.set_outcome(TransactionOutcome.NOT_EXECUTED)
        elif phase in {"commit", "rollback"}:
            safe.set_outcome(TransactionOutcome.UNKNOWN)
        safe.__suppress_context__ = True
        return safe

    @classmethod
    def contains_exit_signal(cls, error: BaseException) -> bool:
        """判断是否包含 SystemExit/KeyboardInterrupt 等不应吞并的进程退出信号。"""
        if isinstance(error, BaseExceptionGroup):
            return any(cls.contains_exit_signal(item) for item in error.exceptions)
        return not isinstance(error, (Exception, asyncio.CancelledError))

    @classmethod
    def _translate_commit_group_leaves(
        cls, group: BaseExceptionGroup, *, dialect=None
    ) -> list[DatabaseException]:
        leaves: list[DatabaseException] = []
        for item in group.exceptions:
            if (
                isinstance(item, BaseExceptionGroup)
                and item.__cause__ is None
                and item.__context__ is None
            ):
                leaves.extend(cls._translate_commit_group_leaves(item, dialect=dialect))
            else:
                leaves.append(cls.translate_commit_failure(item, dialect=dialect))
        return leaves

    @classmethod
    def translate_commit_failure(cls, error: BaseException, *, dialect=None) -> DatabaseException:
        """提交阶段异常统一转为不可重试的未知结果数据库异常，绝不吞并进程退出信号。"""
        if not isinstance(error, BaseException):
            raise TypeError("数据库异常翻译只接受 BaseException 实例")
        if cls.contains_exit_signal(error):
            raise TypeError("提交阶段异常翻译不接受进程退出信号")
        if isinstance(error, BaseExceptionGroup):
            leaves = cls._translate_commit_group_leaves(error, dialect=dialect)
            if len(leaves) == 1:
                cls._retain_transaction_outcomes(error, leaves[0])
                return leaves[0]
            chosen = next(
                (item for item in leaves if item.outcome is TransactionOutcome.COMMITTED),
                next(
                    (
                        item
                        for item in leaves
                        if "category" in item.context
                        and item.context["category"] not in {"database", "statement_cancelled"}
                    ),
                    next(
                        (
                            item
                            for item in leaves
                            if "category" in item.context and item.context["category"] != "database"
                        ),
                        leaves[0],
                    ),
                ),
            )
            if chosen.outcome is TransactionOutcome.COMMITTED:
                safe: DatabaseException = AfterCommitException(context=dict(chosen.context))
            else:
                safe = DatabaseException(error_code=chosen.error_code, context=dict(chosen.context))
                safe.set_outcome(TransactionOutcome.UNKNOWN)
            safe.__cause__ = BaseExceptionGroup("提交阶段多项失败", leaves)
            cls._retain_transaction_outcomes(error, safe)
            safe.__suppress_context__ = True
            return safe
        translated = cls.translate(error, dialect=dialect, phase="commit")
        if isinstance(translated, DatabaseException):
            return translated
        name = cls._normalize_dialect(dialect)
        if isinstance(error, asyncio.CancelledError):
            category = "statement_cancelled"
        elif isinstance(error, TimeoutError):
            category = "statement_timeout"
        elif isinstance(error, OSError):
            category = "connection"
        else:
            category = "database"
        context = {"category": category, "phase": "commit"}
        if name is not None:
            context["dialect"] = name
        safe = DatabaseException(error_code=cls._error_code(category), context=context)
        safe.set_outcome(TransactionOutcome.UNKNOWN)
        cls._retain_transaction_outcomes(error, safe)
        return safe

    @classmethod
    def _codes(cls, original):
        if original is not None and not isinstance(original, BaseException):
            raise TypeError("数据库原始异常必须是 BaseException 实例")
        state = None
        code = None
        # asyncpg 的 SQLAlchemy 适配层把 SQLSTATE 放在包装异常或其 cause 上。
        visited = set()
        while original is not None and id(original) not in visited:
            visited.add(id(original))
            for attribute in ("sqlstate", "pgcode"):
                value = getattr(original, attribute, None)
                if isinstance(value, str) and re.fullmatch(r"[0-9A-Z]{5}", value):
                    state = state or value
            for attribute in ("sqlite_errorcode", "errno", "code", "err_code"):
                value = getattr(original, attribute, None)
                if type(value) is int:
                    code = code if code is not None else value
            args = original.args
            if args and type(args[0]) is int and code is None:
                code = args[0]
            if args and code is None:
                value = getattr(args[0], "code", None)
                if type(value) is int:
                    code = value
            original = original.__cause__
        return state, code

    @classmethod
    def _is_driver_error(cls, error: BaseException) -> bool:
        return any(
            base.__module__.split(".")[0] in cls._DRIVERS
            and base.__name__ in {"Error", "DatabaseError", "PostgresError"}
            for base in type(error).__mro__
        )

    @staticmethod
    def _error_code(category):
        return {
            "unique": DatabaseErrorCodes.UNIQUE_VIOLATION,
            "foreign_key": DatabaseErrorCodes.FOREIGN_KEY_VIOLATION,
            "not_null": DatabaseErrorCodes.NOT_NULL_VIOLATION,
            "check": DatabaseErrorCodes.CHECK_VIOLATION,
            "integrity": DatabaseErrorCodes.INTEGRITY_VIOLATION,
            "programming": DatabaseErrorCodes.PROGRAMMING_ERROR,
            "connection": DatabaseErrorCodes.CONNECTION_FAILED,
            "pool_timeout": DatabaseErrorCodes.POOL_TIMEOUT,
            "statement_timeout": DatabaseErrorCodes.STATEMENT_TIMEOUT,
            "statement_cancelled": DatabaseErrorCodes.STATEMENT_CANCELLED,
            "deadlock": DatabaseErrorCodes.DEADLOCK,
            "serialization": DatabaseErrorCodes.SERIALIZATION_FAILURE,
            "data": DatabaseErrorCodes.DATA_ERROR,
        }.get(category, DatabaseErrorCodes.ERROR)

    @classmethod
    @contextmanager
    def boundary(cls, *, dialect=None, phase="execute"):
        """截断驱动异常链；保留独立清理原因及非数据库异常。"""
        if not isinstance(phase, str) or phase not in cls._PHASES:
            raise ValueError(f"未登记的数据库阶段：{phase!r}")
        failure = None
        try:
            yield
        except BaseException as error:
            failure = cls.translate(error, dialect=dialect, phase=phase)
            if failure is error and not isinstance(error, DatabaseException):
                raise
        if failure is not None:
            try:
                raise failure from failure.__cause__
            finally:
                # contextlib.throw 的调用方仍可能处于异常处理中，须在 raise 后清除。
                failure.__context__ = None

    @classmethod
    def install(cls, engine) -> None:
        """给驱动失败附加安全诊断投影，不干预方言内部的异常类型判断。"""
        if not event.contains(engine, "handle_error", cls._handle_error):
            event.listen(engine, "handle_error", cls._handle_error, retval=True)

    @classmethod
    def _handle_error(cls, context):
        error = context.sqlalchemy_exception or context.original_exception
        safe = cls.translate(error, dialect=context.dialect)
        if safe is not error:
            error.__safe_diagnostic__ = safe.__safe_diagnostic__

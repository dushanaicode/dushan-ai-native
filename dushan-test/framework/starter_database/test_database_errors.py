import asyncio
import json
import traceback
from io import StringIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from loguru import logger
from redis.exceptions import ResponseError
from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    insert,
    select,
)
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.requests import Request

from framework.common.diagnostics.exception_trace_formatter import ExceptionTraceFormatter
from framework.common.diagnostics.safe_exception_diagnostics import SafeExceptionDiagnostics
from framework.common.exception.constants.global_error_code_constants import (
    GlobalErrorCodeConstants,
)
from framework.common.exception.exceptions.illegal_argument_exception import (
    IllegalArgumentException,
)
from framework.common.exception.exceptions.service_exception import ServiceException
from framework.starter_cache.core.cache_generation_coordinator import CacheGenerationCoordinator
from framework.starter_cache.definitions.constants.cache_error_codes import CacheErrorCodes
from framework.starter_cache.exception.cache_exception import CacheException
from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.after_commit_exception import AfterCommitException
from framework.starter_database.exception.database_error_translator import DatabaseErrorTranslator
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.session.managed_async_session import ManagedAsyncSession
from framework.starter_job.exception.job_result_unknown import JobResultUnknown
from framework.starter_logging.core.logger_configurator import LoggerConfigurator
from framework.starter_mq.definitions.constants.mq_error_codes import MQErrorCodes
from framework.starter_mq.exception.message_result_unknown import MessageResultUnknown
from framework.starter_mq.exception.mq_exception import MQException
from framework.starter_security.definitions.constants.security_error_codes import (
    SecurityErrorCodes,
)
from framework.starter_security.exception.security_exception import SecurityException
from framework.starter_web.exception.exception_response_builder import ExceptionResponseBuilder
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler


def driver_error(*, state=None, code=None):
    original = Exception("opaque-private-row postgresql://private-user:private-pass@db/private-db")
    if state is not None:
        original.sqlstate = state
    if code is not None:
        original.args = (code, original.args[0])
    return DBAPIError(
        "INSERT INTO private_table VALUES ('opaque-private-sql')",
        {"value": "opaque-private-param"},
        original,
    )


@pytest.mark.parametrize(
    ("dialect", "state", "code", "category", "retryable"),
    [
        ("postgresql", "23505", None, "unique", False),
        ("postgresql", "23503", None, "foreign_key", False),
        ("postgresql", "23502", None, "not_null", False),
        ("postgresql", "23514", None, "check", False),
        ("kingbase", "42601", None, "programming", False),
        ("opengauss", "08006", None, "connection", False),
        ("postgresql", "57014", None, "statement_cancelled", False),
        ("postgresql", "40001", None, "serialization", True),
        ("postgresql", "40P01", None, "deadlock", True),
        ("mysql", "40001", 1213, "deadlock", True),
        ("mysql", "HY000", 1205, "statement_timeout", False),
        ("oceanbase", "23000", 1062, "unique", False),
        ("mysql", "23000", 1452, "foreign_key", False),
        ("mysql", "23000", 1048, "not_null", False),
        ("mysql", "HY000", 3819, "check", False),
        ("mysql", "HY000", 2013, "connection", False),
        ("dm", None, -6602, "unique", False),
        ("dm", None, -6603, "foreign_key", False),
        ("dm", None, -6604, "check", False),
        ("dm", None, -6606, "not_null", False),
        ("dm", None, -6407, "statement_timeout", False),
        ("dm", None, -2007, "programming", False),
        ("postgresql", "23000", None, "integrity", False),
        ("postgresql", "22003", None, "data", False),
    ],
)
def test_structured_driver_classification(dialect, state, code, category, retryable):
    safe = DatabaseErrorTranslator.translate(driver_error(state=state, code=code), dialect=dialect)
    assert isinstance(safe, DatabaseException)
    assert safe.context["category"] == category
    assert safe.retryable is retryable
    assert "opaque-private" not in repr(vars(safe))
    assert safe.__cause__ is None and safe.__context__ is None


@pytest.mark.parametrize("outer_kind", ["database", "driver", "group"])
def test_translation_keeps_only_distinct_safe_transaction_evidence(outer_kind):
    unknown = DatabaseException(msg="private inner detail").set_outcome(TransactionOutcome.UNKNOWN)
    unknown.__cause__ = driver_error(code=1213)
    committed = AfterCommitException(msg="private committed detail")
    wrapper = RuntimeError("private wrapper detail")
    wrapper.__cause__ = ExceptionGroup("private group detail", [unknown, unknown])
    wrapper.__context__ = committed
    if outer_kind == "database":
        error = DatabaseException()
        error.retryable = True
    elif outer_kind == "driver":
        error = driver_error(code=1213)
    else:
        error = ExceptionGroup("batch", [driver_error(code=1213)])
    error.__cause__ = wrapper
    error.__context__ = unknown
    committed.__context__ = error

    safe = DatabaseErrorTranslator.translate(error, dialect="mysql")
    assert safe.__context__ is None
    assert isinstance(safe.__cause__, BaseExceptionGroup)
    evidence = safe.__cause__.exceptions
    assert len(evidence) == 2
    assert {item.outcome for item in evidence} == {
        TransactionOutcome.UNKNOWN,
        TransactionOutcome.COMMITTED,
    }
    for item in evidence:
        assert item is not unknown and item is not committed
        assert item.__cause__ is item.__context__ is item.__traceback__ is None
        assert not item.retryable
    rendered = "".join(traceback.format_exception(safe))
    assert "private" not in rendered
    if isinstance(safe, DatabaseException):
        assert not safe.retryable


def test_driver_boundary_keeps_independent_outcome_when_raising_from_none():
    inner = DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)
    with pytest.raises(DatabaseException) as failure:
        with DatabaseErrorTranslator.boundary(dialect="mysql"):
            try:
                raise inner
            except DatabaseException:
                raise driver_error(code=1213) from None
    safe = failure.value
    assert safe.error_code is DatabaseErrorCodes.DEADLOCK
    assert safe.__context__ is None and safe.retryable is False
    assert isinstance(safe.__cause__, DatabaseException)
    assert safe.__cause__.outcome is TransactionOutcome.UNKNOWN
    assert safe.__cause__ is not inner and safe.__cause__.__traceback__ is None
    assert "opaque-private" not in "".join(traceback.format_exception(safe))


def test_grouped_wrapper_does_not_retain_driver_or_original_diagnostics():
    inner = DatabaseException(context={"phase": "commit", "vendor_code": 1213})
    inner.set_outcome(TransactionOutcome.UNKNOWN)
    inner.__cause__ = driver_error(code=1213)
    wrapper = RuntimeError("opaque-private-wrapper")
    wrapper.__cause__ = inner
    error = DatabaseException(cause=ExceptionGroup("batch", [wrapper]))
    safe = DatabaseErrorTranslator.translate(error)
    assert isinstance(safe.__cause__, BaseExceptionGroup)
    (evidence,) = safe.__cause__.exceptions
    assert evidence.outcome is TransactionOutcome.UNKNOWN
    assert evidence.context == {"outcome": "unknown"}
    assert evidence.__cause__ is evidence.__context__ is None
    assert "opaque-private" not in "".join(traceback.format_exception(safe))


def test_commit_group_keeps_independent_unknown_alongside_committed_result():
    group = ExceptionGroup("batch", [AfterCommitException()])
    group.__context__ = DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)
    safe = DatabaseErrorTranslator.translate_commit_failure(group)
    assert safe.outcome is TransactionOutcome.COMMITTED
    assert isinstance(safe.__cause__, DatabaseException)
    assert safe.__cause__.outcome is TransactionOutcome.UNKNOWN


def test_unknown_message_never_implies_duplicate_or_retry():
    unknown = OperationalError("private sql", {}, Exception("duplicate key deadlock timeout"))
    safe = DatabaseErrorTranslator.translate(unknown, dialect="postgresql")
    assert safe.error_code == DatabaseErrorCodes.ERROR
    assert not safe.retryable
    pool = DatabaseErrorTranslator.translate(PoolTimeoutError("private pool url"))
    assert pool.error_code == DatabaseErrorCodes.POOL_TIMEOUT
    assert not pool.retryable
    user_error = ValueError("application input")
    assert DatabaseErrorTranslator.translate(user_error) is user_error


def test_commit_outcome_and_cancellation_are_not_retryable():
    error = driver_error(state="40001")
    assert DatabaseErrorTranslator.translate(error, phase="commit").retryable is False
    cancellation = asyncio.CancelledError()
    group = BaseExceptionGroup("cleanup", [cancellation, error])
    translated = DatabaseErrorTranslator.translate(group, phase="commit")
    assert translated.exceptions[0] is cancellation
    assert translated.exceptions[1].context["category"] == "serialization"
    assert not translated.exceptions[1].retryable
    committed = AfterCommitException()
    assert DatabaseErrorTranslator.translate(committed).committed is True


@pytest.fixture
def sqlite_constraints():
    engine = create_engine("sqlite://")
    DatabaseErrorTranslator.install(engine)
    metadata = MetaData()
    parent = Table(
        "safe_parent",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("name", String, nullable=False, unique=True),
        CheckConstraint("id > 0"),
    )
    child = Table(
        "safe_child",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("parent_id", ForeignKey(parent.c.id)),
    )
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        metadata.create_all(connection)
        connection.execute(insert(parent), {"id": 1, "name": "baseline"})
    try:
        yield engine, parent, child
    finally:
        engine.dispose()


@pytest.mark.parametrize("category", ["unique", "foreign_key", "not_null", "check"])
def test_real_constraints_classify_and_rollback_whole_transaction(sqlite_constraints, category):
    engine, parent, child = sqlite_constraints
    statements = {
        "unique": insert(parent).values(id=2, name="baseline"),
        "foreign_key": insert(child).values(id=1, parent_id=999),
        "not_null": insert(parent).values(id=2, name=None),
        "check": insert(parent).values(id=-1, name="invalid"),
    }
    with pytest.raises(DatabaseException) as failure:
        with DatabaseErrorTranslator.boundary(dialect=engine.dialect):
            with engine.begin() as connection:
                connection.execute(insert(parent), {"id": 10, "name": "rolled-back"})
                connection.execute(statements[category])
    assert failure.value.context["category"] == category
    assert failure.value.__cause__ is None and failure.value.__context__ is None
    with engine.connect() as connection:
        assert connection.execute(select(parent.c.id)).scalars().all() == [1]
        assert connection.execute(select(child.c.id)).scalars().all() == []


def test_real_executemany_failure_rolls_back_partial_batch(sqlite_constraints):
    engine, parent, _ = sqlite_constraints
    with pytest.raises(DatabaseException) as failure:
        with DatabaseErrorTranslator.boundary(dialect=engine.dialect):
            with engine.begin() as connection:
                connection.execute(
                    insert(parent),
                    [
                        {"id": 2, "name": "first-batch-row"},
                        {"id": 3, "name": "baseline"},
                    ],
                )
    assert failure.value.error_code == DatabaseErrorCodes.UNIQUE_VIOLATION
    with engine.connect() as connection:
        assert connection.execute(select(parent.c.name)).scalars().all() == ["baseline"]


def unsafe_chained_failure():
    original = driver_error(state="23505")
    safe = DatabaseErrorTranslator.translate(original, dialect="postgresql")
    # 模拟 SQLAlchemy handle_error 在返回替代异常后强制挂接的原始原因。
    safe.__cause__ = original
    safe.__context__ = original.orig
    return safe


@pytest.mark.parametrize("debug", [False, True])
async def test_http_response_and_third_party_trace_never_receive_raw_driver(debug):
    received = []
    reporter = type("Reporter", (), {"on_error": staticmethod(received.append)})()
    handler = GlobalExceptionHandler(debug=debug, trace_reporter=reporter)
    error = unsafe_chained_failure()
    response = await handler.handle_business_exception(
        Request({"type": "http", "path": "/database"}), error
    )
    assert response.status_code == 200
    payload = json.loads(response.body)
    assert payload["code"] == DatabaseErrorCodes.UNIQUE_VIOLATION.code
    assert bool(payload["error"] and "debug" in payload["error"]) is debug
    exported = received[0]
    assert exported is not error
    assert (
        exported.__cause__ is None
        and exported.__context__ is None
        and exported.__traceback__ is None
    )
    serialized = (
        response.body.decode()
        + "".join(traceback.format_exception(exported))
        + repr(vars(exported))
    )
    for secret in ("private-user", "private-pass", "private_table", "opaque-private"):
        assert secret not in serialized


@pytest.mark.parametrize("grouped", [False, True])
def test_loguru_and_debug_group_trace_exclude_raw_cause_and_source(grouped):
    error = unsafe_chained_failure()
    if grouped:
        wrapper = RuntimeError("opaque-private-wrapper")
        wrapper.__cause__ = error
        error = ExceptionGroup("opaque-private-group", [wrapper, error])
    output = StringIO()
    sink = logger.add(
        output, format="{message}{extra[exception_trace]}", backtrace=True, diagnose=True
    )
    try:
        logger.patch(LoggerConfigurator._patch_record).opt(exception=error).error("数据库操作失败")
    finally:
        logger.remove(sink)
    payload = ExceptionResponseBuilder.build(
        DatabaseErrorCodes.ERROR, "数据库操作失败", exc=error, debug=True
    )
    serialized = (
        output.getvalue() + json.dumps(payload) + "".join(ExceptionTraceFormatter.format(error))
    )
    assert "DatabaseException" in output.getvalue()
    for secret in ("private-user", "private-pass", "private_table", "opaque-private"):
        assert secret not in serialized


async def test_cache_invalidation_failure_preserves_committed_write_and_original_error(
    database_case,
):
    database, Item, mapper = database_case
    upstream = ResponseError("opaque-cache-upstream")
    client = SimpleNamespace(eval=AsyncMock(side_effect=upstream))
    failures = []

    async def invalidate():
        try:
            await CacheGenerationCoordinator().begin(client, "generation")
        except CacheException as error:
            assert error.__cause__ is upstream
            failures.append(error)
            raise

    async with asyncio.timeout(5):
        with pytest.raises(AfterCommitException) as failure:
            async with database.transaction():
                await mapper.insert(Item(value="written"))
                database.after_commit(invalidate, name="cache-invalidate")
        assert [item.value for item in await mapper.select_list()] == ["written"]

    client.eval.assert_awaited_once()
    (original,) = failures
    assert original.error_code is CacheErrorCodes.OPERATION_FAILED
    assert original.retryable is True
    error = failure.value
    assert error.error_code is DatabaseErrorCodes.AFTER_COMMIT_FAILED
    assert error.context["phase"] == "after_commit"
    assert error.outcome is TransactionOutcome.COMMITTED
    assert error.committed is True and error.retryable is False
    assert "已提交" in str(error)
    assert isinstance(error.__cause__, BaseExceptionGroup)
    (leaf,) = error.__cause__.exceptions
    assert isinstance(leaf, CacheException)
    assert leaf is not original
    assert leaf.error_code is CacheErrorCodes.OPERATION_FAILED
    assert leaf.retryable is True
    assert leaf.__cause__ is leaf.__context__ is leaf.__traceback__ is None
    assert original.__cause__ is upstream
    assert "opaque-cache-upstream" not in "".join(traceback.format_exception(error))


async def test_after_commit_diagnostics_hide_upstream_text_and_keep_independent_unknown():
    unknown = DatabaseException(msg="opaque-private-inner").set_outcome(TransactionOutcome.UNKNOWN)
    unknown.__cause__ = driver_error(code=1213)
    upstream = ResponseError("opaque-private-upstream")
    upstream.__context__ = unknown
    cache = CacheException(
        CacheErrorCodes.OPERATION_FAILED, msg="opaque-private-component", cause=upstream
    )
    error = AfterCommitException(cause=ExceptionGroup("opaque-private-group", [cache]))
    translated = DatabaseErrorTranslator.translate(error)

    assert translated.outcome is TransactionOutcome.COMMITTED and not translated.retryable
    related = translated.__cause__
    assert isinstance(related, BaseExceptionGroup)
    (evidence,) = [item for item in related.exceptions if isinstance(item, DatabaseException)]
    assert evidence is not unknown and evidence.outcome is TransactionOutcome.UNKNOWN
    assert evidence.__cause__ is evidence.__context__ is None
    (cache_leaf,) = [item for item in related.exceptions if isinstance(item, CacheException)]
    assert cache_leaf is not cache
    assert cache_leaf.error_code is CacheErrorCodes.OPERATION_FAILED
    assert cache_leaf.retryable is True
    assert cache_leaf.__cause__ is cache_leaf.__context__ is cache_leaf.__traceback__ is None
    assert cache.__cause__ is upstream
    assert "opaque-private" not in "".join(traceback.format_exception(translated))

    received = []
    handler = GlobalExceptionHandler(
        debug=True, trace_reporter=SimpleNamespace(on_error=received.append)
    )
    output = StringIO()
    sink = logger.add(output, format="{message}")
    try:
        async with asyncio.timeout(5):
            response = await handler.handle_business_exception(
                Request({"type": "http", "path": "/database"}), translated
            )
    finally:
        logger.remove(sink)
    payload = json.loads(response.body)
    assert payload["code"] == DatabaseErrorCodes.AFTER_COMMIT_FAILED.code
    assert "已提交" in payload["message"]
    assert "debug" in payload["error"] and "retryable" not in payload["error"]
    (reported,) = received
    assert reported is not translated
    assert "CacheException" in output.getvalue()
    exported = (
        output.getvalue() + response.body.decode() + "".join(traceback.format_exception(reported))
    )
    assert "opaque-private" not in exported
    assert "private_table" not in exported


def test_safe_diagnostics_retains_after_commit_and_cleanup_failure_classes():
    committed = AfterCommitException()
    committed.__cause__ = ExceptionGroup(
        "opaque-private-group", [unsafe_chained_failure(), RuntimeError("opaque-private-row")]
    )
    safe = SafeExceptionDiagnostics.snapshot(committed)
    assert safe.committed and not safe.retryable
    rendered = "".join(traceback.format_exception(safe))
    assert "RuntimeError" in rendered and "DatabaseException" in rendered
    assert "opaque-private" not in rendered


async def test_managed_flush_integrity_failure_keeps_transaction_atomic(database_case):
    database, Item, mapper = database_case
    with pytest.raises(DatabaseException) as failure:
        async with database.transaction() as session:
            first = Item(value="first")
            session.add(first)
            await session.flush()
            identifier = first.id
            session.expunge(first)
            session.add(Item(id=identifier, value="second"))
            await session.flush()
    assert failure.value.error_code == DatabaseErrorCodes.UNIQUE_VIOLATION
    assert await mapper.count() == 0


async def test_commit_acknowledgement_loss_never_retries_or_claims_rollback(
    database_case, monkeypatch
):
    database, Item, mapper = database_case
    commit = ManagedAsyncSession.commit
    attempts = []

    async def lost_acknowledgement(session):
        await commit(session)
        attempts.append(1)
        raise driver_error(state="08006")

    with monkeypatch.context() as patch:
        patch.setattr(ManagedAsyncSession, "commit", lost_acknowledgement)
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction():
                await mapper.insert(Item(value="committed-before-disconnect"))
    assert failure.value.error_code == DatabaseErrorCodes.CONNECTION_FAILED
    assert failure.value.context["phase"] == "commit"
    assert failure.value.outcome is TransactionOutcome.UNKNOWN
    assert failure.value.context["outcome"] == "unknown"
    assert not failure.value.retryable
    assert not getattr(failure.value, "committed", False)
    assert attempts == [1]
    assert await mapper.count() == 1


@pytest.mark.parametrize("bad_phase", ["unknown", "", "COMMIT", None, 123])
def test_translator_rejects_unregistered_phase_at_entry(bad_phase):
    deadlock = driver_error(state="40P01")
    with pytest.raises(ValueError, match="未登记的数据库阶段") as caught:
        DatabaseErrorTranslator.translate(deadlock, dialect="postgresql", phase=bad_phase)
    assert caught.value.__cause__ is deadlock

    ordinary = ValueError("business input")
    with pytest.raises(ValueError, match="未登记的数据库阶段") as ordinary_caught:
        DatabaseErrorTranslator.translate(ordinary, phase=bad_phase)
    assert ordinary_caught.value.__cause__ is ordinary

    existing = DatabaseException(error_code=DatabaseErrorCodes.ERROR)
    with pytest.raises(ValueError, match="未登记的数据库阶段") as existing_caught:
        DatabaseErrorTranslator.translate(existing, phase=bad_phase)
    assert existing_caught.value.__cause__ is existing

    with pytest.raises(ValueError, match="未登记的数据库阶段"):
        with DatabaseErrorTranslator.boundary(phase=bad_phase):
            pass


@pytest.mark.parametrize("invalid_input", [None, "not-an-exception", 42, object()])
def test_translator_rejects_non_exception_and_handles_empty_args(invalid_input):
    with pytest.raises(TypeError, match="BaseException"):
        DatabaseErrorTranslator.translate(invalid_input)

    empty_orig = Exception()
    assert empty_orig.args == ()
    empty_orig.sqlstate = "23505"
    safe = DatabaseErrorTranslator.translate(
        DBAPIError("INSERT INTO t VALUES (1)", {}, empty_orig), dialect="postgresql"
    )
    assert isinstance(safe, DatabaseException)
    assert safe.error_code == DatabaseErrorCodes.UNIQUE_VIOLATION


@pytest.mark.parametrize(
    ("phase", "expected_outcome"),
    [
        ("begin", TransactionOutcome.NOT_EXECUTED),
        ("connect", TransactionOutcome.NOT_EXECUTED),
        ("execute", None),
        ("flush", None),
        ("commit", TransactionOutcome.UNKNOWN),
        ("rollback", TransactionOutcome.UNKNOWN),
        ("savepoint", None),
        ("close", None),
        ("after_commit", None),
    ],
)
def test_dm_timeout_preserves_phase_and_outcome_contract(phase, expected_outcome):
    timeout_error = driver_error(code=-6407)
    safe = DatabaseErrorTranslator.translate(timeout_error, dialect="dm", phase=phase)
    assert isinstance(safe, DatabaseException)
    assert safe.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
    assert safe.context["dialect"] == "dm"
    assert safe.context["vendor_code"] == -6407
    assert safe.context["category"] == "statement_timeout"
    assert safe.context["phase"] == phase
    assert safe.outcome is expected_outcome
    assert safe.retryable is False
    assert safe.committed is False


def test_after_commit_outcome_cannot_be_downgraded_and_survives_safe_diagnostic():
    committed = AfterCommitException(context={"phase": "close"})
    assert committed.committed is True
    assert committed.outcome is TransactionOutcome.COMMITTED
    assert committed.context["outcome"] == "committed"
    with pytest.raises(ValueError, match="已提交"):
        committed.set_outcome(TransactionOutcome.UNKNOWN)
    translated = DatabaseErrorTranslator.translate(committed, phase="commit")
    assert translated is committed
    assert translated.committed is True
    assert translated.outcome is TransactionOutcome.COMMITTED
    assert translated.context["phase"] == "close"

    safe = SafeExceptionDiagnostics.snapshot(committed)
    assert safe.committed is True
    assert safe.outcome is TransactionOutcome.COMMITTED
    assert safe.context["outcome"] == "committed"
    assert safe.context["phase"] == "close"
    assert not safe.retryable


def test_database_exception_outcome_is_monotonic_and_safe_diagnostic_ignores_forged_context():
    committed = DatabaseException(error_code=DatabaseErrorCodes.ERROR).set_outcome(
        TransactionOutcome.COMMITTED
    )
    with pytest.raises(ValueError, match="降级"):
        committed.set_outcome(TransactionOutcome.UNKNOWN)
    with pytest.raises(ValueError, match="降级"):
        committed.set_outcome(TransactionOutcome.ROLLED_BACK)
    translated = DatabaseErrorTranslator.translate(committed, phase="commit")
    assert translated is committed
    assert translated.outcome is TransactionOutcome.COMMITTED
    assert translated.committed is True
    assert not translated.retryable

    unknown = DatabaseException(error_code=DatabaseErrorCodes.CONNECTION_FAILED).set_outcome(
        TransactionOutcome.UNKNOWN
    )
    with pytest.raises(ValueError, match="降级"):
        unknown.set_outcome(TransactionOutcome.ROLLED_BACK)
    with pytest.raises(ValueError, match="降级"):
        unknown.set_outcome(TransactionOutcome.NOT_EXECUTED)
    unknown.set_outcome(TransactionOutcome.UNKNOWN)
    assert unknown.outcome is TransactionOutcome.UNKNOWN

    forged = DatabaseException(
        error_code=DatabaseErrorCodes.ERROR, context={"category": "database", "outcome": "forged"}
    )
    assert forged.outcome is None
    safe = SafeExceptionDiagnostics.snapshot(forged)
    assert safe.outcome is None
    assert "outcome" not in safe.context


def test_translate_commit_failure_rejects_exit_signals_and_preserves_group_classification():
    for signal in (SystemExit(2), KeyboardInterrupt()):
        with pytest.raises(TypeError, match="退出信号"):
            DatabaseErrorTranslator.translate_commit_failure(signal)
        with pytest.raises(TypeError, match="退出信号"):
            DatabaseErrorTranslator.translate_commit_failure(
                BaseExceptionGroup("signals", [signal, driver_error(state="08006")])
            )

    grouped = ExceptionGroup("batch", [driver_error(state="08006")])
    safe = DatabaseErrorTranslator.translate_commit_failure(grouped, dialect="postgresql")
    assert isinstance(safe, DatabaseException)
    assert safe.error_code == DatabaseErrorCodes.CONNECTION_FAILED
    assert safe.context["category"] == "connection"
    assert safe.context["phase"] == "commit"
    assert safe.outcome is TransactionOutcome.UNKNOWN
    assert not safe.retryable

    mixed = BaseExceptionGroup("mixed", [asyncio.CancelledError(), driver_error(state="08006")])
    mixed_safe = DatabaseErrorTranslator.translate_commit_failure(mixed, dialect="postgresql")
    assert mixed_safe.error_code == DatabaseErrorCodes.CONNECTION_FAILED
    assert mixed_safe.outcome is TransactionOutcome.UNKNOWN
    assert isinstance(mixed_safe.__cause__, BaseExceptionGroup)


@pytest.mark.parametrize(
    ("factory", "expected_type", "expected_code"),
    [
        (
            lambda cause: MQException(MQErrorCodes.CAPACITY, msg="opaque-private-mq", cause=cause),
            MQException,
            MQErrorCodes.CAPACITY,
        ),
        (
            lambda cause: CacheException(
                CacheErrorCodes.OPERATION_FAILED, msg="opaque-private-cache", cause=cause
            ),
            CacheException,
            CacheErrorCodes.OPERATION_FAILED,
        ),
        (
            lambda cause: ServiceException(
                GlobalErrorCodeConstants.BAD_REQUEST, msg="opaque-private-service", cause=cause
            ),
            ServiceException,
            GlobalErrorCodeConstants.BAD_REQUEST,
        ),
        (
            lambda cause: IllegalArgumentException(
                GlobalErrorCodeConstants.BAD_REQUEST, msg="opaque-private-arg", cause=cause
            ),
            IllegalArgumentException,
            GlobalErrorCodeConstants.BAD_REQUEST,
        ),
        (
            lambda cause: SecurityException(
                SecurityErrorCodes.DENIED, detail="opaque-private-sec", cause=cause
            ),
            SecurityException,
            SecurityErrorCodes.DENIED,
        ),
    ],
)
@pytest.mark.parametrize("grouped", [True, False])
def test_after_commit_preserves_controlled_business_error_without_mutating_original(
    factory, expected_type, expected_code, grouped
):
    upstream = TimeoutError("opaque-private-upstream")
    original = factory(upstream)
    cause = ExceptionGroup("opaque-private-group", [original]) if grouped else original
    error = AfterCommitException(cause=cause)

    translated = DatabaseErrorTranslator.translate(error)
    assert translated.outcome is TransactionOutcome.COMMITTED and not translated.retryable
    if grouped:
        assert isinstance(translated.__cause__, BaseExceptionGroup)
        (leaf,) = translated.__cause__.exceptions
    else:
        leaf = translated.__cause__
    assert isinstance(leaf, expected_type)
    assert leaf is not original
    assert leaf.error_code is expected_code
    assert leaf.__cause__ is leaf.__context__ is leaf.__traceback__ is None
    assert original.__cause__ is upstream
    assert "opaque-private" not in "".join(traceback.format_exception(translated))


@pytest.mark.parametrize(
    "second_error_factory",
    [
        lambda: MQException(MQErrorCodes.UNKNOWN, cause=ConnectionError("opaque-private-host")),
        lambda: _wrap_error(
            RuntimeError("opaque-private-wrapper"), ConnectionError("opaque-private-host")
        ),
        lambda: TimeoutError("opaque-private-timeout"),
    ],
)
def test_after_commit_mixed_callbacks_keep_every_branch_and_redact_private_text(
    second_error_factory,
):
    first = MQException(MQErrorCodes.CLOSED)
    second = second_error_factory()
    error = AfterCommitException(cause=ExceptionGroup("opaque-private-group", [first, second]))

    translated = DatabaseErrorTranslator.translate(error)
    assert isinstance(translated.__cause__, BaseExceptionGroup)
    leaves = translated.__cause__.exceptions
    assert len(leaves) == 2
    assert isinstance(leaves[0], MQException)
    assert leaves[0].error_code is MQErrorCodes.CLOSED
    assert leaves[0] is not first
    assert leaves[1] is not second
    assert leaves[1].__cause__ is leaves[1].__context__ is leaves[1].__traceback__ is None
    assert "opaque-private" not in "".join(traceback.format_exception(translated))


def _wrap_error(outer: BaseException, cause: BaseException) -> BaseException:
    outer.__cause__ = cause
    return outer


@pytest.mark.parametrize("signal_cls", [MessageResultUnknown, JobResultUnknown])
@pytest.mark.parametrize("mode", ["explicit", "implicit", "mixed_group", "parallel_group"])
def test_unknown_result_signals_survive_driver_translation_without_leaking_text(signal_cls, mode):
    signal = signal_cls("opaque-private-signal")
    deadlock = driver_error(code=1213)
    if mode == "explicit":
        deadlock.__cause__ = signal
        source: BaseException = deadlock
    elif mode == "implicit":
        deadlock.__context__ = signal
        source = deadlock
    elif mode == "mixed_group":
        deadlock.__cause__ = ExceptionGroup(
            "opaque-private-both",
            [signal, DatabaseException().set_outcome(TransactionOutcome.ROLLED_BACK)],
        )
        source = deadlock
    else:
        source = ExceptionGroup("opaque-private-parallel", [signal, deadlock])

    safe = DatabaseErrorTranslator.translate(source, dialect="mysql")
    if mode == "parallel_group":
        assert isinstance(safe, BaseExceptionGroup)
        assert safe.exceptions[0] is signal
        assert isinstance(safe.exceptions[1], DatabaseException)
        assert safe.exceptions[1].error_code is DatabaseErrorCodes.DEADLOCK
        return

    assert isinstance(safe, DatabaseException)
    assert safe.error_code is DatabaseErrorCodes.DEADLOCK
    assert safe.retryable is False
    if mode == "mixed_group":
        assert isinstance(safe.__cause__, BaseExceptionGroup)
        leaves = safe.__cause__.exceptions
        (retained_signal,) = [item for item in leaves if isinstance(item, signal_cls)]
        (retained_db,) = [item for item in leaves if isinstance(item, DatabaseException)]
        assert retained_db.outcome is TransactionOutcome.ROLLED_BACK
    else:
        retained_signal = safe.__cause__
        assert isinstance(retained_signal, signal_cls)
    assert retained_signal is not signal
    assert retained_signal.args == ()
    assert retained_signal.__cause__ is retained_signal.__context__ is None
    assert retained_signal.__traceback__ is None
    assert signal.args == ("opaque-private-signal",)
    rendered = "".join(traceback.format_exception(safe)) + "".join(
        traceback.format_exception(SafeExceptionDiagnostics.snapshot(safe))
    )
    assert "opaque-private" not in rendered

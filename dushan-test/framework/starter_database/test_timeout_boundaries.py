import asyncio
from time import monotonic
from uuid import uuid4

import pytest
from sqlalchemy import MetaData, String, func, literal_column, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.orm import mapped_column

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import external_database_params
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.connection.connection_factory import ConnectionFactory
from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.after_commit_exception import AfterCommitException
from framework.starter_database.exception.database_error_translator import DatabaseErrorTranslator
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.model.base_do import BaseDO
from framework.starter_database.query.authentication_reader import AuthenticationReader
from framework.starter_database.session.managed_async_session import ManagedAsyncSession
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_job.core.job_settlement import has_irreversible_job_outcome
from framework.starter_mq.core.consumer_invoker import (
    _has_irreversible_outcome as mq_has_irreversible_outcome,
)


def _timeout_settings(
    tmp_path,
    *,
    statement_timeout: float = 0.15,
    connect_timeout: float = 0.15,
    url: str | None = None,
    pool_size: int = 2,
) -> DatabaseSettings:
    values = ConfigFactory.values()["config"]["models"]["database"]
    target_url = url or f"sqlite+aiosqlite:///{(tmp_path / 'timeout.sqlite').as_posix()}"
    values.update(
        enabled=True,
        health_check_enabled=False,
        replication_check_enabled=False,
        slow_query_enabled=False,
        connect_timeout_seconds=connect_timeout,
        sources=[
            dict(
                name="primary",
                url=target_url,
                role="primary",
                weight=100,
                pool=None,
                tls=None,
            )
        ],
    )
    values["pool"].update(size=pool_size, max_overflow=0, timeout_seconds=statement_timeout)
    return DatabaseSettings.model_validate(values)


def _flatten_causes(error: BaseException) -> list[BaseException]:
    collected: list[BaseException] = []
    visited: set[int] = set()
    pending = [error]
    while pending:
        current = pending.pop()
        if id(current) in visited:
            continue
        visited.add(id(current))
        collected.append(current)
        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)
        if current.__cause__ is not None:
            pending.append(current.__cause__)
    return collected


def _flatten_exception_links(error: BaseException) -> list[BaseException]:
    collected: list[BaseException] = []
    visited: set[int] = set()
    pending = [error]
    while pending:
        current = pending.pop()
        if id(current) in visited:
            continue
        visited.add(id(current))
        collected.append(current)
        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)
        if current.__cause__ is not None:
            pending.append(current.__cause__)
        if current.__context__ is not None:
            pending.append(current.__context__)
    return collected


def test_connection_factory_builds_driver_connect_timeout_args():
    for url_text, key, expected in (
        ("mysql+aiomysql://u:p@127.0.0.1:3306/db", "connect_timeout", 2.5),
        ("oceanbase+aiomysql://u:p@127.0.0.1:2881/db", "connect_timeout", 2.5),
        ("postgresql+asyncpg://u:p@127.0.0.1:5432/db", "timeout", 2.5),
        ("kingbase+asyncpg://u:p@127.0.0.1:54321/db", "timeout", 2.5),
        ("sqlite+aiosqlite:///:memory:", "timeout", 2.5),
    ):
        dialect = make_url(url_text).get_dialect(_is_async=True)
        args = ConnectionFactory.driver_connect_args(dialect, 2.5)
        assert args[key] == expected


def test_connection_factory_builds_opengauss_driver_connect_timeout_args():
    pytest.importorskip(
        "opengauss_sqlalchemy",
        reason="openGauss 方言属可选依赖组 database-domestic，未安装时跳过",
    )
    dialect = make_url("opengauss+asyncpg://u:p@127.0.0.1:5432/db").get_dialect(_is_async=True)
    args = ConnectionFactory.driver_connect_args(dialect, 2.5)
    assert args["timeout"] == 2.5


async def test_transaction_begin_timeout_reports_not_executed(tmp_path, monkeypatch):
    database = SessionProvider(_timeout_settings(tmp_path, statement_timeout=0.05))
    released = asyncio.Event()

    async def hanging_begin(_session):
        await asyncio.wait_for(released.wait(), timeout=1.0)

    async with database.lifespan():
        monkeypatch.setattr(ManagedAsyncSession, "begin", hanging_begin)
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction():
                pytest.fail("timed-out begin must not enter transaction body")
        assert failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
        assert failure.value.context["phase"] == "begin"
        assert failure.value.outcome is TransactionOutcome.NOT_EXECUTED
        assert not failure.value.retryable
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_transaction_execute_and_flush_timeouts_report_rolled_back(tmp_path, monkeypatch):
    database = SessionProvider(_timeout_settings(tmp_path, statement_timeout=0.05))
    never = asyncio.Event()

    async def slow_base_call(self, *args, **kwargs):
        await asyncio.wait_for(never.wait(), timeout=1.0)

    async with database.lifespan():
        with monkeypatch.context() as patch:
            patch.setattr(AsyncSession, "execute", slow_base_call)
            with pytest.raises(DatabaseException) as failure:
                async with database.transaction() as session:
                    await session.execute(select(literal_column("1")))
        assert failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
        assert failure.value.context["phase"] == "execute"
        assert failure.value.outcome is TransactionOutcome.ROLLED_BACK
        assert not failure.value.retryable
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0

        with monkeypatch.context() as patch:
            patch.setattr(AsyncSession, "flush", slow_base_call)
            with pytest.raises(DatabaseException) as flush_failure:
                async with database.transaction():
                    pass
        assert flush_failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
        assert flush_failure.value.context["phase"] == "flush"
        assert flush_failure.value.outcome is TransactionOutcome.ROLLED_BACK
        assert not flush_failure.value.retryable


@pytest.mark.parametrize(
    ("method_name", "expected_phase", "call_args"),
    [
        ("execute", "execute", (select(literal_column("1")),)),
        ("scalar", "execute", (select(literal_column("1")),)),
        ("stream", "execute", (select(literal_column("1")),)),
        ("get", "execute", (object, 1)),
        ("get_one", "execute", (object, 1)),
        ("merge", "execute", (object(),)),
        ("delete", "execute", (object(),)),
        ("refresh", "execute", (object(),)),
        ("flush", "flush", ()),
    ],
)
async def test_managed_async_session_all_query_and_orm_methods_enforce_timeout(
    tmp_path, monkeypatch, method_name, expected_phase, call_args
):
    database = SessionProvider(_timeout_settings(tmp_path, statement_timeout=0.05))
    never = asyncio.Event()

    async def slow_base_method(self, *args, **kwargs):
        await asyncio.wait_for(never.wait(), timeout=1.0)

    async with database.lifespan():
        monkeypatch.setattr(AsyncSession, method_name, slow_base_method)
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction() as session:
                await getattr(session, method_name)(*call_args)
        assert failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
        assert failure.value.context["phase"] == expected_phase
        assert failure.value.outcome is TransactionOutcome.ROLLED_BACK
        assert not failure.value.retryable
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_transaction_commit_timeout_reports_unknown_and_never_retries(tmp_path, monkeypatch):
    database = SessionProvider(_timeout_settings(tmp_path, statement_timeout=0.05))
    never = asyncio.Event()
    invalidated = []
    original_invalidate = ManagedAsyncSession.invalidate

    async def slow_commit(_session):
        await asyncio.wait_for(never.wait(), timeout=1.0)

    async def track_invalidate(self):
        invalidated.append(True)
        return await original_invalidate(self)

    async with database.lifespan():
        monkeypatch.setattr(ManagedAsyncSession, "commit", slow_commit)
        monkeypatch.setattr(ManagedAsyncSession, "invalidate", track_invalidate)
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction() as session:
                await session.execute(select(literal_column("1")))
        assert failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
        assert failure.value.context["phase"] == "commit"
        assert failure.value.outcome is TransactionOutcome.UNKNOWN
        assert not failure.value.retryable
        assert not failure.value.committed
        assert invalidated
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_transaction_rollback_timeout_marks_unknown_and_invalidates(tmp_path, monkeypatch):
    database = SessionProvider(
        _timeout_settings(tmp_path, statement_timeout=0.5, connect_timeout=0.05)
    )
    never = asyncio.Event()
    invalidated = []
    original_invalidate = ManagedAsyncSession.invalidate

    async def slow_rollback(_session):
        await asyncio.wait_for(never.wait(), timeout=1.0)

    async def track_invalidate(self):
        invalidated.append(True)
        return await original_invalidate(self)

    deadlock = Exception("deadlock")
    deadlock.sqlstate = "40P01"

    async with database.lifespan():
        monkeypatch.setattr(ManagedAsyncSession, "rollback", slow_rollback)
        monkeypatch.setattr(ManagedAsyncSession, "invalidate", track_invalidate)
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction():
                raise DatabaseErrorTranslator.translate(
                    DBAPIError("UPDATE", {}, deadlock), dialect="postgresql", phase="execute"
                )
        assert failure.value.error_code == DatabaseErrorCodes.DEADLOCK
        assert failure.value.outcome is TransactionOutcome.UNKNOWN
        assert not failure.value.retryable
        assert invalidated
        assert any(
            isinstance(item, DatabaseException)
            and item.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
            and item.context.get("phase") == "rollback"
            for item in _flatten_causes(failure.value)
        )
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_post_commit_close_timeout_preserves_committed_and_runs_callbacks(
    tmp_path, monkeypatch
):
    database = SessionProvider(
        _timeout_settings(tmp_path, statement_timeout=0.5, connect_timeout=0.05)
    )
    never = asyncio.Event()
    called = []
    invalidated = []
    original_invalidate = ManagedAsyncSession.invalidate

    async def slow_close(_session):
        await asyncio.wait_for(never.wait(), timeout=1.0)

    async def track_invalidate(self):
        invalidated.append(True)
        return await original_invalidate(self)

    async with database.lifespan():
        monkeypatch.setattr(ManagedAsyncSession, "close", slow_close)
        monkeypatch.setattr(ManagedAsyncSession, "invalidate", track_invalidate)
        with pytest.raises(AfterCommitException) as failure:
            async with database.transaction() as session:
                await session.execute(select(literal_column("1")))
                database.after_commit(lambda: called.append("ran"))
        assert failure.value.committed is True
        assert failure.value.outcome is TransactionOutcome.COMMITTED
        assert failure.value.context["phase"] == "close"
        assert called == ["ran"]
        assert invalidated
        assert any(
            isinstance(item, DatabaseException)
            and item.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
            and item.context.get("phase") == "close"
            for item in _flatten_causes(failure.value)
        )
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_user_timeout_error_inside_transaction_is_not_rewritten(tmp_path):
    database = SessionProvider(_timeout_settings(tmp_path, statement_timeout=0.5))
    async with database.lifespan():
        with pytest.raises(TimeoutError, match="upstream http timeout"):
            async with database.transaction() as session:
                await session.execute(select(literal_column("1")))
                raise TimeoutError("upstream http timeout")
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_swallowed_statement_timeout_inside_transaction_cannot_commit(tmp_path, monkeypatch):
    database = SessionProvider(_timeout_settings(tmp_path, statement_timeout=0.05))
    never = asyncio.Event()

    async def slow_base_execute(self, *args, **kwargs):
        await asyncio.wait_for(never.wait(), timeout=1.0)

    async with database.lifespan():
        monkeypatch.setattr(AsyncSession, "execute", slow_base_execute)
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction() as session:
                try:
                    await session.execute(select(literal_column("1")))
                except DatabaseException:
                    pass
        assert failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
        assert failure.value.outcome is TransactionOutcome.ROLLED_BACK
        assert not failure.value.committed


@pytest.mark.parametrize("invalidation_mode", ["timeout", "runtime_error"])
async def test_transaction_timeout_then_business_error_and_invalidation_failure_marks_unknown(
    tmp_path, monkeypatch, invalidation_mode
):
    database = SessionProvider(
        _timeout_settings(tmp_path, statement_timeout=0.05, connect_timeout=0.05)
    )
    never = asyncio.Event()

    async def slow_base_execute(self, *args, **kwargs):
        await asyncio.wait_for(never.wait(), timeout=1.0)

    async def fail_invalidate(self):
        if invalidation_mode == "timeout":
            await asyncio.wait_for(never.wait(), timeout=1.0)
        raise RuntimeError("physical invalidation exploded")

    async with database.lifespan():
        monkeypatch.setattr(AsyncSession, "execute", slow_base_execute)
        monkeypatch.setattr(ManagedAsyncSession, "invalidate", fail_invalidate)
        with pytest.raises(RuntimeError, match="business error after timeout") as caught:
            async with database.transaction() as session:
                try:
                    await session.execute(select(literal_column("1")))
                except DatabaseException:
                    raise RuntimeError("business error after timeout") from None
        assert mq_has_irreversible_outcome(caught.value) is True
        assert has_irreversible_job_outcome(caught.value) is True
        assert any(
            isinstance(item, DatabaseException)
            and item.outcome is TransactionOutcome.UNKNOWN
            and not item.retryable
            for item in _flatten_causes(caught.value)
        )
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_authentication_reader_execute_timeout_reports_statement_timeout(
    tmp_path, monkeypatch
):
    identifier = uuid4().hex[:12]
    AuthRecord = type(
        "AuthTimeout_" + identifier,
        (BaseDO,),
        {
            "__tablename__": "auth_timeout_" + identifier,
            "metadata": MetaData(),
            "token": mapped_column(String(32), nullable=False),
        },
    )
    database = SessionProvider(_timeout_settings(tmp_path, statement_timeout=0.05))
    never = asyncio.Event()

    async with database.lifespan():
        original_connect = AsyncEngine.connect

        class SlowConn:
            def __init__(self, inner):
                self._inner = inner
                self.invalidated = False

            async def execute(self, statement, parameters=None):
                await asyncio.wait_for(never.wait(), timeout=1.0)

            async def invalidate(self):
                self.invalidated = True
                await self._inner.invalidate()

            async def close(self):
                await self._inner.close()

        created = []

        async def wrapped_connect(self):
            inner = await original_connect(self)
            conn = SlowConn(inner)
            created.append(conn)
            return conn

        monkeypatch.setattr(AsyncEngine, "connect", wrapped_connect)
        reader = AuthenticationReader(database, (AuthRecord,))
        with pytest.raises(DatabaseException) as failure:
            await reader.read(select(AuthRecord.id))
        assert failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
        assert failure.value.context["phase"] == "execute"
        assert created and created[0].invalidated is True
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_authentication_reader_close_timeout_preserves_primary_execute_timeout(
    tmp_path, monkeypatch
):
    identifier = uuid4().hex[:12]
    AuthRecord = type(
        "AuthDualTimeout_" + identifier,
        (BaseDO,),
        {
            "__tablename__": "auth_dual_timeout_" + identifier,
            "metadata": MetaData(),
            "token": mapped_column(String(32), nullable=False),
        },
    )
    database = SessionProvider(
        _timeout_settings(tmp_path, statement_timeout=0.05, connect_timeout=0.05)
    )
    never = asyncio.Event()

    async with database.lifespan():
        original_connect = AsyncEngine.connect

        class DualTimeoutConn:
            def __init__(self, inner):
                self._inner = inner

            async def execute(self, statement, parameters=None):
                await asyncio.wait_for(never.wait(), timeout=1.0)

            async def invalidate(self):
                await asyncio.wait_for(never.wait(), timeout=1.0)

            async def close(self):
                await self._inner.close()

        created_inner = []

        async def wrapped_connect(self):
            inner = await original_connect(self)
            created_inner.append(inner)
            return DualTimeoutConn(inner)

        monkeypatch.setattr(AsyncEngine, "connect", wrapped_connect)
        reader = AuthenticationReader(database, (AuthRecord,))
        try:
            with pytest.raises(DatabaseException) as failure:
                await reader.read(select(AuthRecord.id))
        finally:
            for inner in created_inner:
                await inner.close()
        assert failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
        assert failure.value.context["phase"] == "execute"
        causes = _flatten_causes(failure.value)
        assert any(
            isinstance(item, DatabaseException)
            and item.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
            and item.context.get("phase") == "close"
            for item in causes
        )
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_authentication_reader_close_timeout_then_invalidation_error_preserves_both(
    tmp_path, monkeypatch
):
    identifier = uuid4().hex[:12]
    AuthRecord = type(
        "AuthCloseFail_" + identifier,
        (BaseDO,),
        {
            "__tablename__": "auth_close_fail_" + identifier,
            "metadata": MetaData(),
            "token": mapped_column(String(32), nullable=False),
        },
    )
    database = SessionProvider(
        _timeout_settings(tmp_path, statement_timeout=0.5, connect_timeout=0.05)
    )
    never = asyncio.Event()

    async with database.lifespan():
        original_connect = AsyncEngine.connect

        class FakeResult:
            def mappings(self):
                return self

            def all(self):
                return []

        class CloseTimeoutThenDbErrorConn:
            def __init__(self, inner):
                self._inner = inner

            async def execute(self, statement, parameters=None):
                return FakeResult()

            async def close(self):
                await asyncio.wait_for(never.wait(), timeout=1.0)

            async def invalidate(self):
                raw = Exception("socket broken")
                raw.sqlstate = "08006"
                raise DBAPIError("CLOSE", {}, raw)

        created_inner = []

        async def wrapped_connect(self):
            inner = await original_connect(self)
            created_inner.append(inner)
            return CloseTimeoutThenDbErrorConn(inner)

        monkeypatch.setattr(AsyncEngine, "connect", wrapped_connect)
        reader = AuthenticationReader(database, (AuthRecord,))
        try:
            with pytest.raises(BaseExceptionGroup) as group:
                await reader.read(select(AuthRecord.id))
        finally:
            for inner in created_inner:
                await inner.close()
        leaves = [
            item for item in _flatten_causes(group.value) if isinstance(item, DatabaseException)
        ]
        assert any(
            item.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
            and item.context.get("phase") == "close"
            for item in leaves
        )
        assert any(
            item.error_code == DatabaseErrorCodes.CONNECTION_FAILED
            and item.context.get("phase") == "close"
            and item.context.get("dialect") == "sqlite"
            and item.__cause__ is None
            and item.__context__ is None
            for item in leaves
        )
        assert group.value.__context__ is None
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_authentication_reader_timed_out_invalidation_db_error_truncates_raw_driver_cause(
    tmp_path, monkeypatch
):
    identifier = uuid4().hex[:12]
    AuthRecord = type(
        "AuthTruncate_" + identifier,
        (BaseDO,),
        {
            "__tablename__": "auth_truncate_" + identifier,
            "metadata": MetaData(),
            "token": mapped_column(String(32), nullable=False),
        },
    )
    database = SessionProvider(
        _timeout_settings(tmp_path, statement_timeout=0.05, connect_timeout=0.05)
    )
    never = asyncio.Event()

    async with database.lifespan():
        original_connect = AsyncEngine.connect

        class LeakConn:
            def __init__(self, inner):
                self._inner = inner

            async def execute(self, statement, parameters=None):
                await asyncio.wait_for(never.wait(), timeout=1.0)

            async def invalidate(self):
                raw = Exception("SECRET_DRIVER_DETAIL_PASSWORD_123")
                raw.sqlstate = "08006"
                raise DBAPIError("SELECT secret_token FROM auth WHERE pwd='secret'", {}, raw)

            async def close(self):
                await self._inner.close()

        created_inner = []

        async def wrapped_connect(self):
            inner = await original_connect(self)
            created_inner.append(inner)
            return LeakConn(inner)

        monkeypatch.setattr(AsyncEngine, "connect", wrapped_connect)
        reader = AuthenticationReader(database, (AuthRecord,))
        try:
            with pytest.raises(DatabaseException) as failure:
                await reader.read(select(AuthRecord.id))
        finally:
            for inner in created_inner:
                await inner.close()
        assert failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
        assert failure.value.context["phase"] == "execute"
        assert isinstance(failure.value.__cause__, BaseExceptionGroup)
        close_exc = failure.value.__cause__.exceptions[0]
        assert isinstance(close_exc, DatabaseException)
        assert close_exc.error_code == DatabaseErrorCodes.CONNECTION_FAILED
        assert close_exc.context["phase"] == "close"
        assert close_exc.context["dialect"] == "sqlite"
        assert close_exc.__cause__ is None
        assert close_exc.__context__ is None
        causes = _flatten_causes(failure.value)
        assert not any(isinstance(item, DBAPIError) for item in causes)
        assert all("SECRET_DRIVER_DETAIL_PASSWORD_123" not in repr(item) for item in causes)
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_authentication_reader_connect_db_error_truncates_raw_driver_cause(
    tmp_path, monkeypatch
):
    identifier = uuid4().hex[:12]
    AuthRecord = type(
        "AuthConnectDb_" + identifier,
        (BaseDO,),
        {
            "__tablename__": "auth_connect_db_" + identifier,
            "metadata": MetaData(),
            "token": mapped_column(String(32), nullable=False),
        },
    )
    database = SessionProvider(
        _timeout_settings(tmp_path, statement_timeout=0.05, connect_timeout=0.05)
    )

    async with database.lifespan():

        async def fail_connect(self):
            raw = Exception("SECRET_CONNECT_PASSWORD_456")
            raw.sqlstate = "08006"
            raise DBAPIError("CONNECT dsn=secret", {}, raw)

        monkeypatch.setattr(AsyncEngine, "connect", fail_connect)
        reader = AuthenticationReader(database, (AuthRecord,))
        with pytest.raises(DatabaseException) as failure:
            await reader.read(select(AuthRecord.id))
        exc = failure.value
        assert exc.error_code == DatabaseErrorCodes.CONNECTION_FAILED
        assert exc.context["phase"] == "connect"
        assert exc.context["dialect"] == "sqlite"
        assert exc.outcome is TransactionOutcome.NOT_EXECUTED
        assert exc.__cause__ is None
        assert exc.__context__ is None
        causes = _flatten_causes(exc)
        assert not any(isinstance(item, DBAPIError) for item in causes)
        assert all("SECRET_CONNECT_PASSWORD_456" not in repr(item) for item in causes)
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


@pytest.mark.parametrize("error_kind", ["runtime_with_cause", "cancelled"])
async def test_authentication_reader_connect_non_db_error_preserves_cause_without_cycle(
    tmp_path, monkeypatch, error_kind
):
    identifier = uuid4().hex[:12]
    AuthRecord = type(
        "AuthConnectNonDb_" + identifier,
        (BaseDO,),
        {
            "__tablename__": "auth_connect_non_db_" + identifier,
            "metadata": MetaData(),
            "token": mapped_column(String(32), nullable=False),
        },
    )
    database = SessionProvider(
        _timeout_settings(tmp_path, statement_timeout=0.05, connect_timeout=0.05)
    )

    async with database.lifespan():

        async def boom_connect(self):
            if error_kind == "cancelled":
                raise asyncio.CancelledError("connect_cancelled")
            try:
                raise ValueError("original_root_cause")
            except ValueError as root:
                raise RuntimeError("connect_wrapper_error") from root

        monkeypatch.setattr(AsyncEngine, "connect", boom_connect)
        reader = AuthenticationReader(database, (AuthRecord,))
        expected_type = asyncio.CancelledError if error_kind == "cancelled" else RuntimeError
        with pytest.raises(expected_type) as failure:
            await reader.read(select(AuthRecord.id))
        exc = failure.value
        assert exc.__cause__ is not exc
        if error_kind == "cancelled":
            assert exc.__cause__ is None
        else:
            assert isinstance(exc.__cause__, ValueError)
            assert str(exc.__cause__) == "original_root_cause"
            assert _flatten_causes(exc) == [exc, exc.__cause__]
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


@pytest.mark.parametrize("error_kind", ["runtime_with_cause", "cancelled"])
async def test_authentication_reader_timed_out_invalidation_non_db_error_has_no_self_cycle(
    tmp_path, monkeypatch, error_kind
):
    identifier = uuid4().hex[:12]
    AuthRecord = type(
        "AuthCloseNonDb_" + identifier,
        (BaseDO,),
        {
            "__tablename__": "auth_close_non_db_" + identifier,
            "metadata": MetaData(),
            "token": mapped_column(String(32), nullable=False),
        },
    )
    database = SessionProvider(
        _timeout_settings(tmp_path, statement_timeout=0.05, connect_timeout=0.05)
    )
    never = asyncio.Event()

    async with database.lifespan():
        original_connect = AsyncEngine.connect

        class NonDbCloseConn:
            def __init__(self, inner):
                self._inner = inner

            async def execute(self, statement, parameters=None):
                await asyncio.wait_for(never.wait(), timeout=1.0)

            async def invalidate(self):
                if error_kind == "cancelled":
                    raise asyncio.CancelledError("close_cancelled")
                try:
                    raise ValueError("close_root_cause")
                except ValueError as root:
                    raise RuntimeError("close_non_db_boom") from root

            async def close(self):
                await self._inner.close()

        created_inner = []

        async def wrapped_connect(self):
            inner = await original_connect(self)
            created_inner.append(inner)
            return NonDbCloseConn(inner)

        monkeypatch.setattr(AsyncEngine, "connect", wrapped_connect)
        reader = AuthenticationReader(database, (AuthRecord,))
        try:
            with pytest.raises(DatabaseException) as failure:
                await reader.read(select(AuthRecord.id))
        finally:
            for inner in created_inner:
                await inner.close()
        assert failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
        assert failure.value.context["phase"] == "execute"
        assert isinstance(failure.value.__cause__, BaseExceptionGroup)
        close_exc = failure.value.__cause__.exceptions[0]
        expected_type = asyncio.CancelledError if error_kind == "cancelled" else RuntimeError
        assert isinstance(close_exc, expected_type)
        assert close_exc.__cause__ is not close_exc
        if error_kind == "cancelled":
            assert close_exc.__cause__ is None
        else:
            assert isinstance(close_exc.__cause__, ValueError)
            assert str(close_exc.__cause__) == "close_root_cause"
        assert close_exc in _flatten_causes(failure.value)
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_authentication_reader_close_db_error_then_invalidation_non_db_error_does_not_leak_context(
    tmp_path, monkeypatch
):
    identifier = uuid4().hex[:12]
    AuthRecord = type(
        "AuthCloseContext_" + identifier,
        (BaseDO,),
        {
            "__tablename__": "auth_close_context_" + identifier,
            "metadata": MetaData(),
            "token": mapped_column(String(32), nullable=False),
        },
    )
    database = SessionProvider(
        _timeout_settings(tmp_path, statement_timeout=0.5, connect_timeout=0.05)
    )

    async with database.lifespan():
        original_connect = AsyncEngine.connect

        class FakeResult:
            def mappings(self):
                return self

            def all(self):
                return []

        class CloseDbThenInvalidationNonDbConn:
            def __init__(self, inner):
                self._inner = inner

            async def execute(self, statement, parameters=None):
                return FakeResult()

            async def close(self):
                raw = Exception("SECRET_AUTH_CLOSE_CONTEXT_789")
                raw.sqlstate = "08006"
                raise DBAPIError("CLOSE secret_auth_sql", {}, raw)

            async def invalidate(self):
                raise RuntimeError("auth_invalidation_non_db_boom")

        created_inner = []

        async def wrapped_connect(self):
            inner = await original_connect(self)
            created_inner.append(inner)
            return CloseDbThenInvalidationNonDbConn(inner)

        monkeypatch.setattr(AsyncEngine, "connect", wrapped_connect)
        reader = AuthenticationReader(database, (AuthRecord,))
        try:
            with pytest.raises(BaseExceptionGroup) as failure:
                await reader.read(select(AuthRecord.id))
        finally:
            for inner in created_inner:
                await inner.close()
        nodes = _flatten_exception_links(failure.value)
        assert any(
            isinstance(item, DatabaseException)
            and item.error_code == DatabaseErrorCodes.CONNECTION_FAILED
            and item.context.get("phase") == "close"
            and item.context.get("dialect") == "sqlite"
            for item in nodes
        )
        invalidation_errors = [
            item
            for item in nodes
            if isinstance(item, RuntimeError) and str(item) == "auth_invalidation_non_db_boom"
        ]
        assert len(invalidation_errors) == 1
        assert invalidation_errors[0].__context__ is None
        assert not any(isinstance(item, DBAPIError) for item in nodes)
        assert all(
            "SECRET_AUTH_CLOSE_CONTEXT_789" not in repr(item)
            and "secret_auth_sql" not in repr(item)
            for item in nodes
        )
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_transaction_close_db_error_then_invalidation_non_db_error_does_not_leak_context(
    tmp_path, monkeypatch
):
    database = SessionProvider(
        _timeout_settings(tmp_path, statement_timeout=0.5, connect_timeout=0.05)
    )
    original_close = AsyncSession.close

    async def fail_close(self):
        await original_close(self)
        raw = Exception("SECRET_TX_CLOSE_CONTEXT_789")
        raw.sqlstate = "08006"
        raise DBAPIError("CLOSE secret_tx_sql", {}, raw)

    async def fail_invalidate(self):
        raise RuntimeError("tx_invalidation_non_db_boom")

    async with database.lifespan():
        monkeypatch.setattr(AsyncSession, "close", fail_close)
        monkeypatch.setattr(AsyncSession, "invalidate", fail_invalidate)
        with pytest.raises(DatabaseException) as failure:
            async with database.transaction() as session:
                await session.execute(select(literal_column("1")))
        nodes = _flatten_exception_links(failure.value)
        assert any(
            isinstance(item, DatabaseException)
            and item.error_code == DatabaseErrorCodes.CONNECTION_FAILED
            and item.context.get("phase") == "close"
            and item.context.get("dialect") == "sqlite"
            for item in nodes
        )
        invalidation_errors = [
            item
            for item in nodes
            if isinstance(item, RuntimeError) and str(item) == "tx_invalidation_non_db_boom"
        ]
        assert len(invalidation_errors) == 1
        assert invalidation_errors[0].__context__ is None
        assert not any(isinstance(item, DBAPIError) for item in nodes)
        assert all(
            "SECRET_TX_CLOSE_CONTEXT_789" not in repr(item) and "secret_tx_sql" not in repr(item)
            for item in nodes
        )
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


async def test_savepoint_commit_timeout_marks_outer_rollback_only(tmp_path, monkeypatch):
    from sqlalchemy.ext.asyncio import AsyncSessionTransaction

    database = SessionProvider(_timeout_settings(tmp_path, statement_timeout=0.05))
    never = asyncio.Event()
    original_commit = AsyncSessionTransaction.commit

    async def slow_savepoint_commit(self):
        if self.nested:
            await asyncio.wait_for(never.wait(), timeout=1.0)
        return await original_commit(self)

    async with database.lifespan():
        monkeypatch.setattr(AsyncSessionTransaction, "commit", slow_savepoint_commit)
        with pytest.raises(DatabaseException) as outer_failure:
            async with database.transaction():
                with pytest.raises(DatabaseException) as sp_failure:
                    async with database.transaction(propagation="nested"):
                        pass
                assert sp_failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
                assert sp_failure.value.context["phase"] == "savepoint"
        assert outer_failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
        assert outer_failure.value.outcome is TransactionOutcome.ROLLED_BACK
        assert database.get_metrics()["pools"]["primary"]["leases"] == 0


@pytest.mark.parametrize(
    "target",
    external_database_params("mysql"),
    ids=lambda target: target["name"],
)
async def test_real_mysql_statement_timeout_bounds_and_pool_detachment(target, tmp_path):
    slow_statement = select(func.sleep(5))
    settings = _timeout_settings(
        tmp_path,
        statement_timeout=0.3,
        connect_timeout=2.0,
        url=target["url"],
        pool_size=2,
    )
    database = SessionProvider(settings)
    async with database.lifespan():
        start = monotonic()
        with pytest.raises(DatabaseException) as read_failure:
            async with database.read_session() as session:
                await session.execute(slow_statement)
        assert monotonic() - start < 2.0
        assert read_failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
        assert read_failure.value.context["phase"] == "execute"
        assert not read_failure.value.retryable

        start = monotonic()
        with pytest.raises(DatabaseException) as tx_failure:
            async with database.transaction() as session:
                await session.execute(slow_statement)
        assert monotonic() - start < 2.0
        assert tx_failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
        assert tx_failure.value.context["phase"] == "execute"
        assert tx_failure.value.outcome is TransactionOutcome.ROLLED_BACK
        assert not tx_failure.value.retryable

        metrics = database.get_metrics()["pools"]["primary"]
        assert metrics["leases"] == 0
        assert metrics["checked_out"] == 0

        async with database.read_session() as session:
            assert (await session.execute(select(literal_column("1")))).scalar_one() == 1

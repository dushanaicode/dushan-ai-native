import asyncio
import math
import threading
from time import monotonic
from types import SimpleNamespace

import pytest

pytest.importorskip("dmAsync", reason="达梦驱动属可选依赖组 database-domestic，未安装时跳过")
pytest.importorskip("dmPython", reason="达梦驱动属可选依赖组 database-domestic，未安装时跳过")

from sqlalchemy import func, literal, literal_column, select, union_all  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from fixtures.config_factory import ConfigFactory  # noqa: E402
from fixtures.database_fixtures import external_database_params  # noqa: E402
from framework.common.exception.exceptions.configuration_exception import (  # noqa: E402
    ConfigurationException,
)
from framework.starter_database.config.database_settings import DatabaseSettings  # noqa: E402
from framework.starter_database.connection.connection_factory import (  # noqa: E402
    ConnectionFactory,
)
from framework.starter_database.definitions.constants.database_error_codes import (  # noqa: E402
    DatabaseErrorCodes,
)
from framework.starter_database.dialects.dm_async_dbapi import DmAsyncDbapi  # noqa: E402
from framework.starter_database.dialects.dm_async_dialect import DmAsyncDialect  # noqa: E402
from framework.starter_database.dialects.dm_connection_worker import (  # noqa: E402
    DmConnectionWorker,
)
from framework.starter_database.exception.database_exception import DatabaseException  # noqa: E402
from framework.starter_database.exception.transaction_outcome import (  # noqa: E402
    TransactionOutcome,
)
from framework.starter_database.session.managed_session import ManagedSession  # noqa: E402
from framework.starter_database.session.session_provider import SessionProvider  # noqa: E402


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


def _dm_slow_statement():
    # DM8 default Oracle mode has no scalar SLEEP() function; a 10-row non-recursive CTE
    # cross-joined 8 times evaluates 10^8 non-constant terms in pure SQL without DDL or recursion.
    digits = union_all(*(select(literal(i).label("n")) for i in range(1, 11))).cte("digits")
    d1, d2, d3, d4, d5, d6, d7, d8 = (digits.alias(f"d{i}") for i in range(1, 9))
    return select(
        func.sum(d1.c.n * d2.c.n + d3.c.n * d4.c.n + d5.c.n * d6.c.n + d7.c.n * d8.c.n)
    ).select_from(d1, d2, d3, d4, d5, d6, d7, d8)


def test_dm_dialect_does_not_inject_zero_connection_timeout():
    _, opts = DmAsyncDialect().create_connect_args(make_url("dm+dushan_async://u:p@127.0.0.1:5236"))
    assert "connection_timeout" not in opts

    _, explicit_opts = DmAsyncDialect().create_connect_args(
        make_url("dm+dushan_async://u:p@127.0.0.1:5236?connection_timeout=7")
    )
    assert explicit_opts["connection_timeout"] == 7


@pytest.mark.parametrize(
    "bad_timeout",
    [None, 0, -1, -0.5, float("nan"), float("inf"), False, True, "5"],
)
async def test_dm_dbapi_rejects_missing_or_non_positive_connection_timeout(bad_timeout):
    kwargs = {"dsn": "127.0.0.1:5236", "user": "SYSDBA", "password": "secret"}
    if bad_timeout is not None:
        kwargs["connection_timeout"] = bad_timeout
    with pytest.raises(ConfigurationException):
        await DmAsyncDbapi._connect(**kwargs)


def test_connection_factory_builds_dm_driver_connect_timeout_args():
    dialect = make_url("dm+dushan_async://u:p@127.0.0.1:5236").get_dialect(_is_async=True)
    args = ConnectionFactory.driver_connect_args(dialect, 2.5)
    assert args["connection_timeout"] == 3
    assert args["login_timeout"] == math.ceil(2.5)


async def test_dm_connect_timeout_wakes_immediately_and_closes_late_connection(monkeypatch):
    import dmAsync

    entered = threading.Event()
    release = threading.Event()
    closed = threading.Event()
    threads: dict[str, int] = {}

    class FakeRawConnection:
        def close(self):
            threads["close"] = threading.get_ident()
            closed.set()

    def slow_connect(*args, **kwargs):
        assert kwargs["connection_timeout"] == 2
        assert kwargs["login_timeout"] == 2
        threads["connect"] = threading.get_ident()
        entered.set()
        release.wait(5)
        return SimpleNamespace(_conn=FakeRawConnection(), closed=False, _timeout=2)

    monkeypatch.setattr(dmAsync, "connect", slow_connect)

    start = monotonic()
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.08):
            await DmAsyncDbapi._connect(
                dsn="127.0.0.1:5236", user="SYSDBA", password="p", connection_timeout=2
            )
    elapsed = monotonic() - start
    assert elapsed < 1.0
    assert entered.wait(1.0)
    release.set()
    assert await asyncio.to_thread(closed.wait, 2.0)
    assert threads["close"] == threads["connect"]


async def test_dm_worker_timeout_detaches_tainted_connection_and_closes_on_same_thread(
    tmp_path, monkeypatch
):
    import dmAsync

    slow_entered = threading.Event()
    slow_release = threading.Event()
    first_closed = threading.Event()
    created_connections = []

    class FakeRawCursor:
        def __init__(self, owner):
            self._owner = owner
            self.description = (("value", None, None, None, None, None, True),)
            self.rowcount = 1
            self.arraysize = 1
            self.lastrowid = None

        def execute(self, operation, parameters=None):
            if "SLOW_PROBE" in operation:
                self._owner.execute_thread = threading.get_ident()
                slow_entered.set()
                slow_release.wait(5)
                self._rows = [(1,)]
            elif "V$instance" in operation:
                self._rows = [("NORMAL",)]
            elif "SELECT USER" in operation:
                self._rows = [("SYSDBA",)]
            else:
                self._rows = [(1,)]

        def fetchall(self):
            return list(self._rows)

        def close(self):
            pass

    class FakeRawConnection:
        def __init__(self, index: int):
            self.index = index
            self.execute_thread: int | None = None
            self.close_thread: int | None = None
            self.closed = False
            self.autocommit = False
            self.local_code = 1
            self.str_case_sensitive = True
            self.version = "8.1.3.1"

        def cursor(self):
            return FakeRawCursor(self)

        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            self.close_thread = threading.get_ident()
            self.closed = True
            if self.index == 0:
                first_closed.set()

    def fake_connect(*args, **kwargs):
        assert kwargs["connection_timeout"] >= 1
        raw = FakeRawConnection(len(created_connections))
        created_connections.append(raw)
        return SimpleNamespace(
            _conn=raw,
            raw=raw,
            closed=False,
            _timeout=kwargs["connection_timeout"],
            version="8.1.3.1",
            max_identifier_length=128,
        )

    monkeypatch.setattr(dmAsync, "connect", fake_connect)

    settings = _timeout_settings(
        tmp_path,
        statement_timeout=0.1,
        connect_timeout=1.0,
        url="dm+dushan_async://SYSDBA:secret@127.0.0.1:5236",
        pool_size=1,
    )
    database = SessionProvider(settings)
    try:
        async with database.lifespan():
            start = monotonic()
            with pytest.raises(DatabaseException) as failure:
                async with database.read_session() as session:
                    await session.execute(select(literal_column("SLOW_PROBE")))
            elapsed = monotonic() - start
            assert elapsed < 1.0
            assert failure.value.error_code == DatabaseErrorCodes.STATEMENT_TIMEOUT
            assert failure.value.context["phase"] == "execute"
            assert not failure.value.retryable

            assert slow_entered.is_set()
            pool_metrics = database.get_metrics()["pools"]["primary"]
            assert pool_metrics["leases"] == 0
            assert pool_metrics["checked_out"] == 0
            pool = database._registry.entries["primary"].engine.pool
            assert all(record.dbapi_connection is None for record in pool._pool._queue._queue)

            # Pool must allocate a fresh connection rather than reusing the still-running thread.
            async with database.read_session() as session:
                assert (await session.execute(select(literal_column("1")))).scalar_one() == 1
            assert len(created_connections) == 2

            slow_release.set()
            assert await asyncio.to_thread(first_closed.wait, 2.0)
            assert created_connections[0].closed is True
            assert created_connections[0].close_thread == created_connections[0].execute_thread
    finally:
        slow_release.set()


async def test_dm_worker_close_and_wait_cancellation_still_executes_close_and_exits():
    worker = DmConnectionWorker()
    blocker_entered = threading.Event()
    blocker_release = threading.Event()
    close_threads: list[int] = []
    worker_threads: list[int] = []

    def blocking_step():
        worker_threads.append(threading.get_ident())
        blocker_entered.set()
        blocker_release.wait(5)

    def close_fn():
        close_threads.append(threading.get_ident())

    try:
        worker.enqueue(blocking_step)
        assert await asyncio.to_thread(blocker_entered.wait, 2.0)
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.05):
                await worker.close_and_wait(close_fn)
        # Replicate TransactionManager._close_session fallback calling terminate() -> enqueue_close().
        worker.enqueue_close(close_fn)
    finally:
        blocker_release.set()

    await asyncio.to_thread(worker._thread.join, 2.0)
    assert not worker._thread.is_alive()
    assert close_threads == worker_threads


def test_slow_statement_for_dm_compiles_without_mysql_sleep_and_passes_managed_validation():
    statement = _dm_slow_statement()
    ManagedSession.validate_statement(statement, readonly=True)
    ManagedSession.validate_statement(statement, readonly=False)
    compiled = str(statement.compile(dialect=DmAsyncDialect()))
    assert "sleep(" not in compiled.lower()
    assert "FROM DUAL" in compiled
    assert "WITH digits" in compiled


@pytest.mark.parametrize(
    "target",
    external_database_params("dm"),
    ids=lambda target: target["name"],
)
async def test_real_dm_statement_timeout_bounds_and_pool_detachment(target, tmp_path):
    slow_statement = _dm_slow_statement()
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

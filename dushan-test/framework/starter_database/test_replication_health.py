import asyncio
import os
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import literal_column, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from fixtures.config_factory import ConfigFactory
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.connection.replication_status import ReplicationStatus
from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.session.session_provider import SessionProvider


class _FakeResult:
    def __init__(self, rows: list[dict]):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return list(self._rows)

    def one(self):
        assert len(self._rows) == 1
        return self._rows[0]


class _FakeConnection:
    def __init__(self, rows: list[dict]):
        self._rows = rows
        self.statements: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def execute(self, statement):
        self.statements.append(str(statement))
        return _FakeResult(self._rows)


def _fake_entry(dialect_name: str, rows: list[dict]):
    connection = _FakeConnection(rows)
    engine = SimpleNamespace(
        dialect=SimpleNamespace(name=dialect_name),
        connect=lambda: connection,
    )
    return SimpleNamespace(engine=engine), connection


def _sqlite_replica_settings(
    tmp_path,
    *,
    health_check_enabled: bool = False,
    replication_check_enabled: bool = True,
    health_check_interval_seconds: float = 30.0,
    max_replication_lag_seconds: float = 5.0,
) -> DatabaseSettings:
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(
        enabled=True,
        health_check_enabled=health_check_enabled,
        replication_check_enabled=replication_check_enabled,
        health_check_interval_seconds=health_check_interval_seconds,
        max_replication_lag_seconds=max_replication_lag_seconds,
        slow_query_enabled=False,
        sources=[
            dict(
                name="primary",
                url=f"sqlite+aiosqlite:///{(tmp_path / 'primary.sqlite').as_posix()}",
                role="primary",
                weight=100,
                pool=None,
                tls=None,
            ),
            dict(
                name="replica",
                url=f"sqlite+aiosqlite:///{(tmp_path / 'replica.sqlite').as_posix()}",
                role="replica",
                weight=100,
                pool=None,
                tls=None,
            ),
        ],
    )
    return DatabaseSettings.model_validate(values)


async def test_postgresql_disconnected_standby_with_equal_lsn_is_unhealthy():
    entry, connection = _fake_entry(
        "postgresql",
        [
            {
                "recovering": True,
                "replay_paused": False,
                "receiver_streaming": False,
                "receive_lsn": "0/3000148",
                "replay_lsn": "0/3000148",
                "replay_lag": Decimal("1.5"),
            }
        ],
    )
    status = await ReplicationStatus.read(entry)
    assert "pg_stat_wal_receiver" in connection.statements[0]
    assert "pg_is_wal_replay_paused" in connection.statements[0]
    assert status["running"] is False
    assert status["receiver_streaming"] is False


@pytest.mark.parametrize(
    ("row", "expected_lag"),
    [
        (
            {
                "recovering": True,
                "replay_paused": False,
                "receiver_streaming": True,
                "receive_lsn": "0/3000148",
                "replay_lsn": "0/3000148",
                "replay_lag": None,
            },
            None,
        ),
        (
            {
                "recovering": True,
                "replay_paused": False,
                "receiver_streaming": True,
                "receive_lsn": "0/3000148",
                "replay_lsn": "0/3000148",
                "replay_lag": Decimal("-2.5"),
            },
            -2.5,
        ),
        (
            {
                "recovering": True,
                "replay_paused": True,
                "receiver_streaming": True,
                "receive_lsn": "0/3000148",
                "replay_lsn": "0/3000148",
                "replay_lag": Decimal("0.2"),
            },
            0.2,
        ),
        (
            {
                "recovering": True,
                "replay_paused": False,
                "receiver_streaming": True,
                "receive_lsn": "0/3000200",
                "replay_lsn": "0/3000148",
                "replay_lag": float("nan"),
            },
            None,
        ),
    ],
)
async def test_postgresql_null_negative_paused_or_non_finite_lag_is_not_healthy(row, expected_lag):
    entry, _ = _fake_entry("postgresql", [row])
    status = await ReplicationStatus.read(entry)
    assert status["running"] is False
    assert status["lag_seconds"] == expected_lag


async def test_postgresql_streaming_standby_at_identical_lsn_reports_zero_lag_healthy():
    entry, _ = _fake_entry(
        "postgresql",
        [
            {
                "recovering": True,
                "replay_paused": False,
                "receiver_streaming": True,
                "receive_lsn": "0/3000148",
                "replay_lsn": "0/3000148",
                "replay_lag": Decimal("120.0"),
            }
        ],
    )
    status = await ReplicationStatus.read(entry)
    assert status["running"] is True
    assert status["lag_seconds"] == 0.0
    assert status["receiver_streaming"] is True


async def test_postgresql_streaming_standby_with_lag_preserves_decimal_seconds():
    entry, _ = _fake_entry(
        "postgresql",
        [
            {
                "recovering": True,
                "replay_paused": False,
                "receiver_streaming": True,
                "receive_lsn": "0/3000200",
                "replay_lsn": "0/3000148",
                "replay_lag": Decimal("1.75"),
            }
        ],
    )
    status = await ReplicationStatus.read(entry)
    assert status["running"] is True
    assert status["lag_seconds"] == 1.75


@pytest.mark.parametrize(
    ("seconds_behind", "expected_running", "expected_lag"),
    [
        (None, False, None),
        (-1, False, -1.0),
        (float("inf"), False, None),
        (0, True, 0.0),
        (Decimal("2.5"), True, 2.5),
    ],
)
async def test_mysql_replication_lag_validation(seconds_behind, expected_running, expected_lag):
    entry, _ = _fake_entry(
        "mysql",
        [
            {
                "Replica_IO_Running": "Yes",
                "Replica_SQL_Running": "Yes",
                "Seconds_Behind_Source": seconds_behind,
            }
        ],
    )
    status = await ReplicationStatus.read(entry)
    assert status["running"] is expected_running
    assert status["lag_seconds"] == expected_lag


async def test_explicit_read_session_rejects_unhealthy_replica(tmp_path, monkeypatch):
    status = {"running": False, "lag_seconds": None}

    async def fake_read(entry):
        return dict(status)

    monkeypatch.setattr(ReplicationStatus, "read", fake_read)
    database = SessionProvider(_sqlite_replica_settings(tmp_path))
    async with database.lifespan():
        with pytest.raises(DatabaseException) as exc_info:
            async with database.read_session(source="replica"):
                pytest.fail("unhealthy explicit replica must be rejected")
        assert exc_info.value.error_code == DatabaseErrorCodes.CONNECTION_FAILED

        status.update(running=True, lag_seconds=0.0)
        await database.check_replication()
        async with database.read_session(source="replica") as session:
            assert database.get_metrics()["pools"]["replica"]["leases"] == 1
            result = await session.execute(select(literal_column("1")))
            assert result.scalar_one() == 1


@pytest.mark.parametrize(
    "bad_status",
    [
        {"running": True, "lag_seconds": None},
        {"running": True, "lag_seconds": -0.5},
        {"running": True, "lag_seconds": float("nan")},
        {"running": True, "lag_seconds": True},
    ],
)
async def test_check_replication_rejects_empty_or_invalid_lag_even_when_running_true(
    tmp_path, monkeypatch, bad_status
):
    async def fake_read(entry):
        return dict(bad_status)

    monkeypatch.setattr(ReplicationStatus, "read", fake_read)
    database = SessionProvider(_sqlite_replica_settings(tmp_path))
    async with database.lifespan():
        result = await database.check_replication()
        assert result["replica"]["healthy"] is False
        assert database.get_metrics()["pools"]["replica"]["healthy"] is False


async def test_replication_check_runs_periodically_without_health_check_enabled(
    tmp_path, monkeypatch
):
    calls = 0
    rechecked = asyncio.Event()
    status = {"running": True, "lag_seconds": 0.0}

    async def fake_read(entry):
        nonlocal calls
        calls += 1
        if calls >= 2:
            rechecked.set()
        return dict(status)

    monkeypatch.setattr(ReplicationStatus, "read", fake_read)
    database = SessionProvider(
        _sqlite_replica_settings(
            tmp_path,
            health_check_enabled=False,
            replication_check_enabled=True,
            health_check_interval_seconds=0.01,
        )
    )
    async with database.lifespan():
        assert database.get_metrics()["monitor"]["state"] == "running"
        status.update(running=False, lag_seconds=None)
        await asyncio.wait_for(rechecked.wait(), timeout=2.0)
        # Allow current monitor iteration to complete its update
        deadline = asyncio.get_running_loop().time() + 2.0
        while database.get_metrics()["pools"]["replica"]["healthy"]:
            assert asyncio.get_running_loop().time() < deadline
            await asyncio.sleep(0.01)
        assert database.get_metrics()["pools"]["replica"]["healthy"] is False
        with pytest.raises(DatabaseException) as exc_info:
            async with database.read_session(source="replica"):
                pytest.fail("replica degraded by periodic replication check must be rejected")
        assert exc_info.value.error_code == DatabaseErrorCodes.CONNECTION_FAILED


def _replication_urls():
    names = ("DUSHAN_PG_REPLICATION_PRIMARY_URL", "DUSHAN_PG_REPLICATION_REPLICA_URL")
    if all(name not in os.environ for name in names):
        pytest.skip(
            "需要设置 DUSHAN_PG_REPLICATION_PRIMARY_URL 与 DUSHAN_PG_REPLICATION_REPLICA_URL "
            "指向已断开 WAL 接收且同位点的真实 PostgreSQL 备库"
        )
    for name in names:
        if name not in os.environ or not os.environ[name].strip():
            raise ValueError(f"{name} 必须非空，主备地址须成对提供")
        try:
            url = make_url(os.environ[name])
        except (ArgumentError, ValueError):
            raise ValueError(f"{name} 地址格式非法") from None
        if url.get_backend_name() != "postgresql" or "+" not in url.drivername or not url.database:
            raise ValueError(f"{name} 必须指定 PostgreSQL 驱动及数据库")
    return os.environ[names[0]], os.environ[names[1]]


async def test_real_postgresql_disconnected_standby_at_identical_lsn_is_unhealthy():
    primary_url, replica_url = _replication_urls()
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(
        enabled=True,
        health_check_enabled=False,
        replication_check_enabled=True,
        slow_query_enabled=False,
        connect_timeout_seconds=5.0,
        sources=[
            dict(name="primary", url=primary_url, role="primary", weight=100, pool=None, tls=None),
            dict(name="replica", url=replica_url, role="replica", weight=100, pool=None, tls=None),
        ],
    )
    database = SessionProvider(DatabaseSettings.model_validate(values))
    async with database.lifespan():
        report = await database.check_replication()
        replica_report = report["replica"]
        assert replica_report["receiver_streaming"] is False
        assert replica_report["running"] is False
        assert replica_report["healthy"] is False
        assert database.get_metrics()["pools"]["replica"]["healthy"] is False
        async with database.read_session() as session:
            assert database.get_metrics()["pools"]["primary"]["leases"] == 1
            await session.execute(select(literal_column("1")))
        with pytest.raises(DatabaseException) as exc_info:
            async with database.read_session(source="replica"):
                pytest.fail("disconnected PostgreSQL standby must not accept explicit reads")
        assert exc_info.value.error_code == DatabaseErrorCodes.CONNECTION_FAILED


@pytest.mark.parametrize(
    ("primary", "replica"),
    [
        ("postgresql+asyncpg://localhost/db", None),
        (None, "postgresql+asyncpg://localhost/db"),
        ("", " "),
        ("invalid-hidden-value", ""),
    ],
)
async def test_incomplete_replication_endpoints_fail_without_echo(monkeypatch, primary, replica):
    for role, value in (("PRIMARY", primary), ("REPLICA", replica)):
        name = f"DUSHAN_PG_REPLICATION_{role}_URL"
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    async with asyncio.timeout(5):
        with pytest.raises((ValueError, pytest.skip.Exception)) as caught:
            await test_real_postgresql_disconnected_standby_at_identical_lsn_is_unhealthy()
    assert isinstance(caught.value, ValueError)
    assert "DUSHAN_PG_REPLICATION" in str(caught.value)
    assert "invalid-hidden-value" not in str(caught.value)


def test_replication_urls_require_both_endpoints(monkeypatch):
    monkeypatch.delenv("DUSHAN_PG_REPLICATION_PRIMARY_URL", raising=False)
    monkeypatch.delenv("DUSHAN_PG_REPLICATION_REPLICA_URL", raising=False)
    with pytest.raises(pytest.skip.Exception, match="DUSHAN_PG_REPLICATION"):
        _replication_urls()
    urls = ("postgresql+asyncpg://localhost/primary", "postgresql+asyncpg://localhost/replica")
    monkeypatch.setenv("DUSHAN_PG_REPLICATION_PRIMARY_URL", urls[0])
    monkeypatch.setenv("DUSHAN_PG_REPLICATION_REPLICA_URL", urls[1])
    assert _replication_urls() == urls

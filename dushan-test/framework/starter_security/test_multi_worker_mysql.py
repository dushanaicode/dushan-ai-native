import asyncio
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter

import httpx
import pytest

from fixtures.database_fixtures import security_mysql_target

ROOT = Path(__file__).resolve().parents[3]


def _mysql_target(cached: bool) -> dict:
    name = "DUSHAN_SECURITY_MYSQL"
    if name not in os.environ:
        pytest.skip(f"cached={cached} 需要本轮独立 MySQL {name}")
    return security_mysql_target(os.environ[name])


@pytest.mark.parametrize("cached", [False, True])
async def test_two_workers_cold_key_and_warm_mysql_authentication(
    security_factory, tmp_path, cached
):
    target = _mysql_target(cached)
    processes, files, clients = [], [], []
    async with security_factory(
        cache=cached, database_target=target, provider_timeout_seconds=4
    ) as case:
        token, session = await case.issue(granted=("read", *(f"resource:{n}" for n in range(63))))
        env = dict(
            os.environ,
            DUSHAN_CONFIG_DIR=str(case.app.state.bootstrap.base_dir),
            DUSHAN_SECURITY_PERMISSION_DELAY="0.8",
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONUTF8="1",
        )
        env["PYTHONPATH"] = os.pathsep.join(
            map(
                str,
                [
                    ROOT / "dushan-backend",
                    ROOT / "dushan-test",
                    ROOT / "dushan-test/framework",
                    tmp_path,
                ],
            )
        )
        try:
            for index in range(2):
                folder = tmp_path / f"worker-{index}"
                folder.mkdir()
                with socket.socket() as reservation:
                    reservation.bind(("127.0.0.1", 0))
                    port = reservation.getsockname()[1]
                process_env = dict(env, **{name: str(folder) for name in ("TEMP", "TMP", "TMPDIR")})
                output = (folder / "server.log").open("w", encoding="utf-8")
                files.append(output)
                process = subprocess.Popen(
                    [
                        sys.executable,
                        "-B",
                        "-m",
                        "starter_security.http_host",
                        "--mysql",
                        "--engine",
                        "uvicorn",
                        "--port",
                        str(port),
                        "--evidence",
                        str(folder),
                    ],
                    cwd=Path.cwd(),
                    env=process_env,
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                processes.append(process)
                client = httpx.AsyncClient(
                    base_url=f"http://127.0.0.1:{port}", timeout=8, trust_env=False
                )
                clients.append(client)
                deadline = perf_counter() + 30
                while True:
                    assert process.poll() is None, (folder / "server.log").read_text(
                        encoding="utf-8"
                    )
                    try:
                        if (await client.get("/health")).json()["data"]["status"] == "ready":
                            break
                    except (httpx.NetworkError, httpx.TimeoutException):
                        pass
                    assert perf_counter() < deadline
                    await asyncio.sleep(0.05)
            headers = {"Authorization": "Bearer " + token}
            cold_started = perf_counter()
            cold = await asyncio.gather(
                *(client.get("/__security_test/protected", headers=headers) for client in clients)
            )
            cold_ms = (perf_counter() - cold_started) * 1000
            assert all(response.json() == {"account": session.account_id} for response in cold)
            cold_stats = [(await client.get("/__security_test/stats")).json() for client in clients]
            assert len({row["pid"] for row in cold_stats}) == 2
            assert sum(row["permission_reads"] for row in cold_stats) == (1 if cached else 2)
            limiter = asyncio.Semaphore(16)

            async def request(index):
                async with limiter:
                    started = perf_counter()
                    response = await clients[index % 2].get(
                        "/__security_test/protected", headers=headers
                    )
                    assert response.json() == {"account": session.account_id}
                    return (perf_counter() - started) * 1000

            started = perf_counter()
            latencies = await asyncio.gather(*(request(index) for index in range(80)))
            elapsed = perf_counter() - started
            stats = [(await client.get("/__security_test/stats")).json() for client in clients]
            result = {
                "cache": cached,
                "database": "MySQL 8.4.9",
                "workers": 2,
                "concurrency": 16,
                "requests": 80,
                "injected_permission_latency_seconds": 0.8,
                "cold_ms": cold_ms,
                "median_ms": median(latencies),
                "p95_ms": quantiles(latencies, n=20)[18],
                "rps": 80 / elapsed,
                "permission_reads": sum(row["permission_reads"] for row in stats),
                "token_reads": sum(row["token_reads"] for row in stats),
                "errors": 0,
            }
            (tmp_path / "measurement.json").write_text(
                json.dumps(result, indent=2), encoding="utf-8"
            )
            assert result["token_reads"] == 82 and result["permission_reads"] == (
                1 if cached else 82
            )
        finally:
            for client in clients:
                try:
                    await client.post("/__security_test/stop")
                except httpx.HTTPError:
                    pass
                await client.aclose()
            for process in processes:
                try:
                    await asyncio.to_thread(process.wait, 15)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    await asyncio.to_thread(process.wait, 10)
                assert process.returncode == 0
            for output in files:
                output.close()
            for index in range(len(processes)):
                closed = json.loads(
                    (tmp_path / f"worker-{index}/closed.json").read_text(encoding="utf-8")
                )
                assert (
                    not closed["ready"]
                    and closed["security_released"]
                    and closed["database_released"]
                    and closed["di_released"]
                )


@pytest.mark.parametrize("cached", [False, True])
async def test_missing_mysql_reports_only_mysql(monkeypatch, tmp_path, cached):
    monkeypatch.delenv("DUSHAN_SECURITY_MYSQL", raising=False)
    monkeypatch.delenv("DUSHAN_SECURITY_TEST_REDIS", raising=False)
    with pytest.raises(pytest.skip.Exception, match="DUSHAN_SECURITY_MYSQL") as reason:
        async with asyncio.timeout(5):
            await test_two_workers_cold_key_and_warm_mysql_authentication(None, tmp_path, cached)
    assert "Redis" not in str(reason.value)
    assert f"cached={cached}" in str(reason.value)


async def test_cached_case_requires_redis_before_creating_tables(monkeypatch, security_factory):
    from . import conftest

    monkeypatch.delenv("DUSHAN_SECURITY_TEST_REDIS", raising=False)
    monkeypatch.setattr(
        conftest,
        "create_async_engine",
        lambda *_: pytest.fail("缺少 Redis 时不得先建表"),
    )
    with pytest.raises(pytest.skip.Exception, match="DUSHAN_SECURITY_TEST_REDIS"):
        async with asyncio.timeout(5), security_factory(cache=True):
            pytest.fail("缺少 Redis 时不得启动应用")


@pytest.mark.parametrize("cached", [False, True])
async def test_worker_passes_verified_mysql_target(monkeypatch, tmp_path, cached):
    target = {
        "name": "mysql",
        "url": "mysql+aiomysql://localhost/isolated",
        "instance_id": "example",
        "run_id": "run_example",
    }
    monkeypatch.setenv("DUSHAN_SECURITY_MYSQL", json.dumps(target))
    monkeypatch.delenv("DUSHAN_SECURITY_TEST_REDIS", raising=False)

    def factory(**options):
        assert options["cache"] is cached and options["database_target"] == target
        raise RuntimeError("mysql only")

    with pytest.raises(RuntimeError, match="mysql only"):
        async with asyncio.timeout(5):
            await test_two_workers_cold_key_and_warm_mysql_authentication(factory, tmp_path, cached)


@pytest.mark.parametrize(
    "raw",
    [
        "null",
        "[]",
        "{}",
        "{",
        '{"url":"sqlite:///other"}',
        '{"url":"mysql+aiomysql://localhost/isolated"}',
    ],
)
def test_bad_mysql_configuration_is_not_a_missing_resource(monkeypatch, raw):
    monkeypatch.setenv("DUSHAN_SECURITY_MYSQL", raw)
    with pytest.raises(ValueError, match="DUSHAN_SECURITY_MYSQL"):
        _mysql_target(False)


async def test_invalid_redis_fails_before_security_setup(monkeypatch, security_factory):
    monkeypatch.setenv("DUSHAN_SECURITY_TEST_REDIS", "null")
    with pytest.raises(ValueError, match="DUSHAN_SECURITY_TEST_REDIS"):
        async with asyncio.timeout(5), security_factory(cache=True):
            pytest.fail("无效 Redis 配置不得启动应用")


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("missing", ["run_id", "instance_id"])
async def test_worker_rejects_incomplete_ownership_before_setup(
    monkeypatch, tmp_path, cached, missing
):
    target = {
        "name": "mysql",
        "url": "mysql+aiomysql://localhost/isolated",
        "instance_id": "example",
        "run_id": "run_example",
    }
    del target[missing]
    monkeypatch.setenv("DUSHAN_SECURITY_MYSQL", json.dumps(target))

    def unexpected(**options):
        pytest.fail("未核实归属就进入应用夹具")

    with pytest.raises(ValueError, match="DUSHAN_SECURITY_MYSQL"):
        async with asyncio.timeout(5):
            await test_two_workers_cold_key_and_warm_mysql_authentication(
                unexpected, tmp_path, cached
            )


@pytest.mark.parametrize("cached", [False, True])
async def test_missing_live_marker_prevents_security_schema_writes(
    monkeypatch, security_factory, cached
):
    from types import SimpleNamespace

    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import create_async_engine

    from fixtures.resource_ownership import ResourceOwnershipError

    from . import conftest

    target = {
        "name": "mysql",
        "url": "mysql+aiomysql://localhost/owned",
        "run_id": "run_example",
        "instance_id": "instance-a",
    }
    engine = create_async_engine("sqlite+aiosqlite://")
    statements = []

    @event.listens_for(engine.sync_engine, "before_cursor_execute", retval=True)
    def identity(conn, cur, stmt, params, ctx, many):
        statements.append(stmt.split()[0])
        if stmt.startswith("SELECT @@server_uuid"):
            return "SELECT ?, ?", (target["instance_id"], "owned")
        return stmt, params

    def forbidden(app):
        pytest.fail("未核实归属就启动应用")

    app = SimpleNamespace(router=SimpleNamespace(lifespan_context=forbidden))
    monkeypatch.setattr(conftest.StarterServer, "create_app", lambda **kwargs: app)
    monkeypatch.setattr(conftest, "create_async_engine", lambda url: engine)
    monkeypatch.setattr(
        conftest, "load_redis_endpoint", lambda name: {"host": "localhost", "port": 6379}
    )
    with pytest.raises(ResourceOwnershipError):
        async with asyncio.timeout(10), security_factory(cache=cached, database_target=target):
            pytest.fail("缺少运行标记不得写入会话")
    assert statements == ["SELECT", "SELECT"]

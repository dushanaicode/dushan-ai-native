from __future__ import annotations

import asyncio
import configparser
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pymysql
import pytest
from redis import Connection
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError

from fixtures import cache_fixtures, database_fixtures
from fixtures.resource_ownership import (
    ExclusiveResourceLock,
    ResourceOwnershipError,
    ensure_within_controlled_temp,
    ensure_within_directory,
    owned_mysql_database,
    owned_redis_database,
)
from framework.starter_cache.config.cache_settings import CacheSettings
from framework.starter_config.provider.bootstrap_config_error import BootstrapConfigError
from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_config.provider.config_provider import ConfigProvider

REPO_ROOT = Path(__file__).resolve().parents[3]
DUSHAN_TEST_DIR = REPO_ROOT / "dushan-test"
TEST_RESOURCES_DIR = DUSHAN_TEST_DIR / "tools/test-resources"


def _load_root_conftest():
    spec = importlib.util.spec_from_file_location(
        "dushan_test_root_conftest", DUSHAN_TEST_DIR / "conftest.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FORBIDDEN_PORTS = frozenset({3306, 33171, 33181, 6379, 6381, 6391, 6392, 48181, 48281, 5871, 5872})


def _find_free_port(exclude: set[int] | None = None) -> int:
    blocked = set(FORBIDDEN_PORTS)
    if exclude is not None:
        blocked.update(exclude)
    for _ in range(50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if port not in blocked:
            return port
    raise RuntimeError("无法分配空闲回环测试端口")


def _is_port_free(port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


_PS_PARAM_RE = re.compile(r"^-[A-Za-z][A-Za-z0-9_]*$")


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _format_ps_args(args: Sequence[str | Sequence[str]]) -> str:
    tokens: list[str] = []
    expect_value = False
    for item in args:
        if isinstance(item, str):
            if not expect_value and _PS_PARAM_RE.fullmatch(item) is not None:
                tokens.append(item)
                expect_value = True
            else:
                tokens.append(_ps_quote(item))
                expect_value = False
        else:
            tokens.append("@(" + ", ".join(_ps_quote(str(part)) for part in item) + ")")
            expect_value = False
    return " ".join(tokens)


def _run_ps1(
    script: Path,
    args: Sequence[str | Sequence[str]],
    env: dict[str, str],
    cwd: Path,
    *,
    timeout: int = 60,
) -> subprocess.CompletedProcess:
    formatted_args = _format_ps_args(args)
    invocation = f"& {_ps_quote(str(script))}" + (f" {formatted_args}" if formatted_args else "")
    command = (
        "$utf8 = [System.Text.UTF8Encoding]::new($false); "
        "[Console]::OutputEncoding = $utf8; "
        "$OutputEncoding = $utf8; "
        "$ErrorActionPreference = 'Stop'; "
        f"{invocation}; "
        "if ($null -ne $LASTEXITCODE) { exit $LASTEXITCODE }"
    )
    return subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            command,
        ],
        cwd=cwd,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=timeout,
    )


def _compile_csharp_exe(source: str, output_exe: Path, work_dir: Path) -> None:
    cs_file = work_dir / f"{output_exe.stem}.cs"
    cs_file.write_text(source, encoding="utf-8")
    ps_script = (
        "$ErrorActionPreference = 'Stop'\n"
        f"$code = [System.IO.File]::ReadAllText({_ps_quote(str(cs_file))}, [System.Text.Encoding]::UTF8)\n"
        f"Add-Type -TypeDefinition $code -OutputAssembly {_ps_quote(str(output_exe))} "
        "-OutputType ConsoleApplication -ReferencedAssemblies @('System.dll', 'System.Core.dll')\n"
    )
    ps_file = work_dir / f"compile_{output_exe.stem}.ps1"
    ps_file.write_text(ps_script, encoding="utf-8")
    env = dict(os.environ, TEMP=str(work_dir), TMP=str(work_dir), TMPDIR=str(work_dir))
    result = _run_ps1(ps_file, [], env, work_dir, timeout=60)
    assert result.returncode == 0, f"编译测试替身失败：{result.stdout}\n{result.stderr}"


def _create_fake_repo(tmp_path: Path) -> Path:
    fake_repo = tmp_path / "repo"
    test_dir = fake_repo / "dushan-test"
    scripts_dir = test_dir / "tools/test-resources"
    scripts_dir.mkdir(parents=True)
    for name in ("pytest.ini", "run-tests.ps1", "run-cache-tests.ps1", "run-database-tests.ps1"):
        shutil.copy2(DUSHAN_TEST_DIR / name, test_dir / name)
    for name in ("resource-common.ps1", "test-resources.ps1", "multidb-resources.ps1"):
        shutil.copy2(TEST_RESOURCES_DIR / name, scripts_dir / name)
    for sub in (
        "server",
        "framework",
        "module_system",
        "module_infra",
        "module_member",
        "module_crm",
        "module_im",
        "deployment",
        "framework/starter_cache",
        "framework/starter_database",
    ):
        (test_dir / sub).mkdir(parents=True, exist_ok=True)
    (fake_repo / "Temp").mkdir(parents=True)
    return fake_repo


def _make_manifest(
    res_root: Path, mysql_port: int, redis_port: int, allowed_dbs: list[int]
) -> Path:
    mysql_data = res_root / "mysql/data"
    redis_dir = res_root / "redis"
    lock_dir = res_root / "locks"
    for folder in (mysql_data, redis_dir, lock_dir):
        folder.mkdir(parents=True, exist_ok=True)
    manifest = res_root / "resources.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "run_id": "run_sym_" + uuid4().hex[:12],
                "resource_root": str(res_root),
                "lock_dir": str(lock_dir),
                "mysql_bin": str(res_root),
                "mysql_datadir": str(mysql_data),
                "mysql_pid_file": str(res_root / "mysql/mysqld.pid"),
                "mysql_port": mysql_port,
                "mysql_pid": 5101,
                "mysql_server_uuid": "uuid-sym-mysql",
                "mysql_runtime_type": "process",
                "redis_dir": str(redis_dir),
                "redis_dir_resolved": str(redis_dir.resolve()),
                "redis_port": redis_port,
                "redis_pid": 35102,
                "redis_server_pid": 2102,
                "redis_run_id": "runid-sym-redis",
                "redis_runtime_type": "process",
                "allowed_redis_dbs": allowed_dbs,
            }
        ),
        encoding="utf-8",
    )
    return manifest


@pytest.fixture
def mysql_owner(tmp_path):
    res_root = tmp_path / "Temp/sym-redis"
    manifest = _make_manifest(res_root, 39601, 39602, [0, 13])
    run_id = json.loads(manifest.read_bytes())["run_id"]
    owner = SimpleNamespace(
        manifest=manifest, sql=[], faults=set(), opened=[], closed=[], marker=uuid4().hex
    )

    def check(stage):
        if stage in owner.faults:
            raise pymysql.OperationalError(2013, owner.marker)

    class FakeConn:
        def __init__(self, database=None, **kwargs):
            self.database = database
            self.role = "admin" if database is None else "work"
            check(self.role + "_connect")
            owner.opened.append(self)
            self._row = None

        def cursor(self):
            return self

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql):
            owner.sql.append(sql)
            if sql.startswith("SELECT @@datadir"):
                check("identity")
                self._row = (
                    str(res_root / "mysql/data"),
                    39601,
                    "uuid-sym-mysql",
                    str(res_root / "mysql/mysqld.pid"),
                    run_id,
                )
            elif sql.startswith("SELECT owner_id"):
                check("marker")
                name = sql.split("`")[1]
                stamp = hashlib.sha256(f"{run_id}:{name}".encode()).hexdigest()
                assert any(stamp in statement for statement in owner.sql)
                self._row = (stamp, self.database)
            else:
                check(sql.split()[0].lower())

        def fetchone(self):
            row, self._row = self._row, None
            return row

        def nextset(self):
            return False

        def close(self):
            owner.closed.append(self)
            check(self.role + "_close")

    owner.connect = FakeConn
    return owner


def _assert_usage_released(manifest):
    record = json.loads(manifest.read_bytes())
    for path in (manifest.parent / "locks").glob("*.lock"):
        probe = ExclusiveResourceLock(
            path, resource_root=manifest.parent, run_id=record["run_id"], purpose="probe"
        )
        probe.acquire()
        probe.release()


@pytest.mark.parametrize("combined", [False, True])
@pytest.mark.parametrize("at_exit", [False, True])
@pytest.mark.parametrize("fault", ["switched", "lost_reply"])
def test_redis_flush_stays_on_verified_socket(
    tmp_path, mysql_owner, monkeypatch, combined, at_exit, fault
):
    # Only replace the transport. Keep redis-py's real handshake, pooling and retry logic.
    sockets = []
    peer = "A"
    exiting = False
    entered = False

    class Transport:
        def __init__(self):
            self.peer = peer
            self.commands = []
            self.closed = False
            sockets.append(self)

        def sendall(self, packet):
            command = bytes(packet).split(b"\r\n")[2::2]
            if command[0] != b"CLIENT":
                self.commands.append(tuple(command))

        def shutdown(self, how):
            pass

        def close(self):
            self.closed = True

    def reply(conn, **kwargs):
        nonlocal peer
        stream = conn._sock
        if not stream.commands:
            return "OK"
        command = stream.commands[-1][0]
        inject = stream.peer == "A" and exiting == at_exit
        if command == b"CONFIG":
            return ["dir", str(mysql_owner.manifest.parent / "redis")]
        if command == b"INFO":
            run = "runid-sym-redis" if stream.peer == "A" else "foreign"
            if inject and fault == "switched":
                peer = "B"
                conn.disconnect()
            return f"run_id:{run}\r\nprocess_id:2102\r\ntcp_port:39602\r\n"
        if command == b"FLUSHDB" and inject and fault == "lost_reply":
            peer = "B"
            conn.disconnect()
            raise RedisConnectionError(mysql_owner.marker)
        return "OK"

    monkeypatch.setattr(Connection, "_connect", lambda self: Transport())
    monkeypatch.setattr(Connection, "can_read", lambda self, *args, **kwargs: False)
    monkeypatch.setattr(Connection, "read_response", reply)
    monkeypatch.setattr("redis.retry.sleep", lambda delay: None)
    options = dict(resource_value=str(mysql_owner.manifest), purpose="offline", repo_root=tmp_path)
    if combined:
        session = owned_mysql_database(
            **options,
            default_prefix="infra_",
            include_redis_db=13,
            open_work_connection=False,
            connect_fn=mysql_owner.connect,
        )
    else:
        session = owned_redis_database(**options, db=13)

    failure = None
    try:
        with session:
            entered = True
            exiting = True
    except ResourceOwnershipError as error:
        failure = str(error)
    assert peer == "B"
    trace = [(s.peer, s.commands) for s in sockets]
    assert all(s.peer == "A" for s in sockets), trace
    verify = [(b"SELECT", b"13"), (b"CONFIG", b"GET", b"dir"), (b"INFO", b"server")]
    flush = [(b"FLUSHDB",)]
    expected = [verify + flush] if at_exit else []
    expected.append(verify + flush if fault == "lost_reply" else verify)
    assert [s.commands for s in sockets] == expected
    assert all(s.closed for s in sockets)
    assert entered == at_exit
    assert failure is not None and mysql_owner.marker not in failure
    assert ("RESULT_UNKNOWN" if fault == "lost_reply" else "DISCONNECTED") in failure
    assert mysql_owner.closed == mysql_owner.opened
    _assert_usage_released(mysql_owner.manifest)


@pytest.mark.parametrize(
    ("fault", "step"),
    [
        ("admin_connect", "admin_connect"),
        ("identity", "verify"),
        ("create", "create"),
        ("work_connect", "work_connect"),
        ("marker", "marker"),
        ("insert", "import"),
        ("work_close", "work_close"),
        ("drop", "drop"),
        ("admin_close", "admin_close"),
    ],
)
def test_mysql_fixture_errors_hide_driver_text(tmp_path, mysql_owner, fault, step, caplog, capsys):
    __tracebackhide__ = True
    mysql_owner.faults.add(fault)
    script = tmp_path / "seed.sql"
    script.write_text("INSERT INTO t VALUES (1)", encoding="utf-8")
    with pytest.raises((ResourceOwnershipError, pymysql.MySQLError)) as caught:
        with owned_mysql_database(
            resource_value=str(mysql_owner.manifest),
            default_prefix="infra_",
            purpose="offline",
            repo_root=tmp_path,
            sql_files=[script],
            connect_fn=mysql_owner.connect,
        ):
            assert fault in {"work_close", "drop", "admin_close"}
    output = capsys.readouterr()
    diagnostic = str(caught.getrepr(style="short", showlocals=True))
    if mysql_owner.marker in diagnostic + caplog.text + output.out + output.err:
        pytest.fail("driver text exposed")
    assert caught.type is ResourceOwnershipError
    assert caught.value.__cause__ is caught.value.__context__ is None
    code = "RESULT_UNKNOWN" if fault in {"create", "insert", "drop"} else "DRIVER_ERROR"
    assert str(caught.value) == f"MySQL step={step} code={code}"
    assert mysql_owner.closed == mysql_owner.opened[::-1]
    _assert_usage_released(mysql_owner.manifest)


@pytest.mark.parametrize(
    "fault",
    [
        "connect",
        "verify",
        "flush",
        "exit",
        "close",
        "lease",
        "both",
        "body",
        "redis_body",
        "no_ack",
    ],
)
def test_redis_fixture_errors_preserve_first_failure(tmp_path, mysql_owner, fault, caplog, capsys):
    __tracebackhide__ = True
    opened = []
    closed = []
    exiting = False

    def check(step):
        if fault == step or (
            exiting and fault in {"both", "body", "redis_body"} and step == "exit"
        ):
            raise ResponseError(mysql_owner.marker)

    class Client:
        def __init__(self, **kwargs):
            check("connect")
            opened.append(self)

        def config_get(self, key):
            check("verify")
            if len(opened) == 2:
                check("lease")
            return {"dir": str(mysql_owner.manifest.parent / "redis")}

        def info(self, section):
            return {"run_id": "runid-sym-redis", "process_id": 2102, "tcp_port": 39602}

        def flushdb(self):
            check("exit" if exiting else "flush")
            return fault != "no_ack"

        def close(self):
            closed.append(self)
            check("close")

    options = dict(
        resource_value=str(mysql_owner.manifest),
        purpose="offline",
        repo_root=tmp_path,
        redis_factory=Client,
    )
    if fault in {"lease", "both", "body"}:
        session = owned_mysql_database(
            **options,
            default_prefix="infra_",
            include_redis_db=13,
            open_work_connection=False,
            connect_fn=mysql_owner.connect,
        )
    else:
        session = owned_redis_database(**options, db=13)
    business = (
        ResponseError("business")
        if fault == "redis_body"
        else pymysql.OperationalError(2013, "business")
    )
    with pytest.raises((ResourceOwnershipError, pymysql.MySQLError, ResponseError)) as caught:
        with session as handle:
            if fault == "lease":
                handle.lease.assert_redis_exclusive(13)
                pytest.fail("lease check returned after verification failed")
            exiting = True
            if fault in {"both", "body"}:
                mysql_owner.faults.add("drop")
            if fault in {"body", "redis_body"}:
                raise business
    output = capsys.readouterr()
    diagnostic = str(caught.getrepr(style="short", showlocals=True))
    if mysql_owner.marker in diagnostic + caplog.text + output.out + output.err:
        pytest.fail("driver text exposed")
    if fault in {"body", "redis_body"}:
        assert caught.value is business
    elif fault == "no_ack":
        assert not exiting
        assert str(caught.value) == "Redis step=flush code=RESULT_UNKNOWN"
    elif fault == "both":
        assert "MySQL step=drop code=RESULT_UNKNOWN" in str(caught.value)
    else:
        step = {"exit": "flush", "lease": "verify"}.get(fault, fault)
        assert str(caught.value) == f"Redis step={step} code=DRIVER_ERROR"
        assert caught.value.__cause__ is caught.value.__context__ is None
    if fault in {"both", "body", "redis_body"}:
        assert any("Redis" in note for note in caught.value.__notes__)
    assert len(closed) == len(opened) and set(closed) == set(opened)
    assert mysql_owner.closed == mysql_owner.opened
    _assert_usage_released(mysql_owner.manifest)


def test_owned_mysql_database_exit_cleans_verified_private_redis_and_guards_mismatch(
    tmp_path, mysql_owner
):
    """owned_mysql_database 退出时对称复验并清理本次占用的私有 Redis 库；失锁或端口复用时零清库。"""
    manifest = mysql_owner.manifest
    res_root = manifest.parent
    mysql_sqls = mysql_owner.sql
    redis_events: list[tuple[str, int]] = []
    redis_state = {"run_id": "runid-sym-redis"}

    class FakeRedis:
        def __init__(self, *, connection_pool, single_connection_client):
            self._db = connection_pool.connection_kwargs["db"]

        def config_get(self, key: str):
            redis_events.append(("verify", self._db))
            return {"dir": str(res_root / "redis")}

        def info(self, section: str):
            return {
                "run_id": redis_state["run_id"],
                "process_id": 2102,
                "tcp_port": 39602,
            }

        def flushdb(self):
            redis_events.append(("flushdb", self._db))
            return True

        def close(self):
            pass

    # 1. 正常进入与退出：私有库 db=0 进出各验各清一次，不碰其他库。
    with owned_mysql_database(
        resource_value=str(manifest),
        default_prefix="infra_",
        purpose="sym_normal",
        repo_root=tmp_path,
        include_redis_db=0,
        open_work_connection=False,
        connect_fn=mysql_owner.connect,
        redis_factory=FakeRedis,
    ):
        assert redis_events == [("verify", 0), ("flushdb", 0)]
    assert redis_events == [("verify", 0), ("flushdb", 0), ("verify", 0), ("flushdb", 0)]
    assert any(sql.startswith("DROP DATABASE") for sql in mysql_sqls)

    # 2. include_redis_db=None：零 Redis 操作。
    mysql_sqls.clear()
    redis_events.clear()
    with owned_mysql_database(
        resource_value=str(manifest),
        default_prefix="infra_",
        purpose="sym_no_redis",
        repo_root=tmp_path,
        include_redis_db=None,
        open_work_connection=False,
        connect_fn=mysql_owner.connect,
        redis_factory=FakeRedis,
    ):
        pass
    assert redis_events == []

    # 3. 退出前丢失 Redis 独占锁：退出零 FLUSHDB，同时 MySQL 独立清理仍正常执行。
    mysql_sqls.clear()
    redis_events.clear()
    with pytest.raises(ResourceOwnershipError, match="独占锁"):
        with owned_mysql_database(
            resource_value=str(manifest),
            default_prefix="infra_",
            purpose="sym_lost_redis_lock",
            repo_root=tmp_path,
            include_redis_db=0,
            open_work_connection=False,
            connect_fn=mysql_owner.connect,
            redis_factory=FakeRedis,
        ) as handle:
            handle.lease.redis_lock.release()
    assert redis_events == [("verify", 0), ("flushdb", 0)]
    assert any(sql.startswith("DROP DATABASE") for sql in mysql_sqls)

    # 4. 退出前 Redis 实例 run_id 变化（端口复用）：退出零 FLUSHDB，报端口复用。
    mysql_sqls.clear()
    redis_events.clear()
    redis_state["run_id"] = "runid-sym-redis"
    with pytest.raises(ResourceOwnershipError, match="端口复用"):
        with owned_mysql_database(
            resource_value=str(manifest),
            default_prefix="infra_",
            purpose="sym_port_reuse",
            repo_root=tmp_path,
            include_redis_db=0,
            open_work_connection=False,
            connect_fn=mysql_owner.connect,
            redis_factory=FakeRedis,
        ):
            redis_state["run_id"] = "foreign-redis-after-entry"
    assert redis_events == [("verify", 0), ("flushdb", 0), ("verify", 0)]
    assert any(sql.startswith("DROP DATABASE") for sql in mysql_sqls)

    # 5. 进入阶段 CREATE DATABASE 失败：零 FLUSHDB，零 DROP DATABASE。
    mysql_sqls.clear()
    redis_events.clear()
    redis_state["run_id"] = "runid-sym-redis"
    mysql_owner.faults.add("create")
    with pytest.raises(ResourceOwnershipError, match="step=create"):
        with owned_mysql_database(
            resource_value=str(manifest),
            default_prefix="infra_",
            purpose="sym_create_fail",
            repo_root=tmp_path,
            include_redis_db=0,
            open_work_connection=False,
            connect_fn=mysql_owner.connect,
            redis_factory=FakeRedis,
        ):
            pass
    assert redis_events == []
    assert all(not sql.startswith("DROP DATABASE") for sql in mysql_sqls)


@pytest.fixture
def framework_env():
    targets = {"DUSHAN_DATABASE_TEST_URLS", "DUSHAN_SECURITY_MYSQL", "DUSHAN_CACHE_TEST_REDIS"}
    return {key: value for key, value in os.environ.items() if key not in targets}


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
@pytest.mark.parametrize("entry", ["database", "redis", "cache_database", "inherited", "security"])
def test_malformed_targets_do_not_echo_input_or_start_pytest(tmp_path, entry, framework_env):
    repo = _create_fake_repo(tmp_path)
    common = repo / "dushan-test/tools/test-resources/resource-common.ps1"
    log = tmp_path / "launched"
    with common.open("a", encoding="ascii") as stream:
        stream.write(
            "\nfunction Invoke-PytestRun { [IO.File]::WriteAllText($env:CALL_LOG, 'pytest') }\n"
        )
    diagnostics = tmp_path / "diagnostics"
    env = dict(framework_env, CALL_LOG=str(log), DIAGNOSTICS=str(diagnostics))
    bad = tmp_path / "bad.json"
    marker = "private-input-marker"
    raw = (
        '{"host":"' + marker + '", bad'
        if entry in {"redis", "security"}
        else '[{"url":"' + marker + '", bad'
    )
    bad.write_text(raw, encoding="utf-8")
    if entry == "database":
        script, args = "run-database-tests.ps1", ["-TargetsFile", str(bad)]
    elif entry in {"inherited", "security"}:
        key = "DUSHAN_SECURITY_MYSQL" if entry == "security" else "DUSHAN_DATABASE_TEST_URLS"
        env[key] = raw
        script, args = "run-tests.ps1", ["-Paths", "framework/starter_database"]
    else:
        script, args = "run-cache-tests.ps1", ["-RedisFile", str(bad)]
        if entry == "cache_database":
            redis = tmp_path / "redis.json"
            redis.write_text('{"host":"localhost","port":33333,"clients":[{"name":"c","db":0}]}')
            args = ["-RedisFile", str(redis), "-DatabaseTargets", str(bad)]
    wrapper = repo / "dushan-test" / script
    with wrapper.open("a", encoding="ascii") as stream:
        stream.write(
            "\ntrap { [IO.File]::WriteAllText($env:DIAGNOSTICS, "
            "(($Error | ForEach-Object { $_.Exception.Message }) -join ' ')); break }\n"
        )
    result = _run_ps1(wrapper, [*args, "-Python", sys.executable], env, repo)
    assert result.returncode != 0 and not log.exists()
    assert marker not in result.stderr + result.stdout + diagnostics.read_text(encoding="utf-8")
    assert "INVALID_JSON" in result.stderr
    assert not list(repo.glob("Temp/**/results.xml"))


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
@pytest.mark.parametrize("entry", ["database", "cache", "inherited"])
def test_framework_holds_usage_until_child_exit_and_rejects_stale_target(
    tmp_path, entry, config_dir, monkeypatch, framework_env
):
    repo = _create_fake_repo(tmp_path)
    single = repo / "Temp/single"
    multi = repo / "Temp/multi"
    for root in (single, multi):
        (root / "locks").mkdir(parents=True)
    target = {
        "name": "mysql",
        "resource_root": str(single),
        "url": "mysql+aiomysql://127.0.0.1:33331/native",
        "run_id": uuid4().hex,
        "instance_id": "mysql-instance",
    }
    record = {
        "tool": "single",
        "schema_version": 2,
        "resource_root": str(single),
        "run_id": target["run_id"],
        "instance_id": target["instance_id"],
        "database_test_urls": [target],
        "redis_port": 33332,
        "allowed_redis_dbs": [0, 1],
    }
    (single / "resources.json").write_text(json.dumps(record), encoding="utf-8")
    pg = {
        "tool": "multidb",
        "schema_version": 2,
        "name": "postgresql",
        "resource_root": str(multi),
        "url": "postgresql+asyncpg://127.0.0.1:33333/native",
        "run_id": uuid4().hex,
        "instance_id": "123456",
        "container_id": "a" * 64,
        "scope_id": "b" * 12,
    }
    published = multi / "resources.json"
    published.write_text(json.dumps([pg]), encoding="utf-8")
    targets = tmp_path / "targets.json"
    targets.write_text(json.dumps([target, pg]), encoding="utf-8")
    fake = tmp_path / "fake.exe"
    log = tmp_path / "child"
    _compile_csharp_exe(
        r"""
using System;
using System.IO;
public static class Program {
    public static int Main(string[] args) {
        File.WriteAllText(Environment.GetEnvironmentVariable("CHILD_LOG"),
                          Environment.GetEnvironmentVariable("DUSHAN_CACHE_TEST_REDIS"));
        string target = Environment.GetEnvironmentVariable("DUSHAN_SECURITY_MYSQL");
        if (target != null) File.WriteAllText(Environment.GetEnvironmentVariable("CHILD_LOG") + ".mysql", target);
        try {
            using (File.Open(Environment.GetEnvironmentVariable("SCHEMA_LOCK"),
                             FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.Read)) {}
        } catch (IOException) { return 23; }
        foreach (string path in Environment.GetEnvironmentVariable("EXPECTED_LOCKS").Split('|')) {
            if (!File.Exists(path)) return 21;
            try {
                using (File.Open(path, FileMode.Open, FileAccess.ReadWrite, FileShare.Read)) return 22;
            } catch (IOException) {}
            string root = Path.GetDirectoryName(Path.GetDirectoryName(path));
            using (File.Open(Path.Combine(root, "lifecycle.lock"), FileMode.Open,
                              FileAccess.ReadWrite, FileShare.Read)) {}
        }
        if (target == null) return 17;
        string junit = args[Array.IndexOf(args, "--junitxml") + 1];
        File.WriteAllText(junit, "<testsuites><testsuite tests='1'/></testsuites>");
        return 0;
    }
}
""",
        fake,
        tmp_path,
    )
    locks = [single / "locks/framework-mysql.lock", multi / "locks/framework-postgresql.lock"]
    # The schema export fixture creates a separate database while framework targets are active.
    env = dict(
        framework_env, CHILD_LOG=str(log), SCHEMA_LOCK=str(single / "locks/mysql-instance.lock")
    )
    cache = {
        "host": "127.0.0.1",
        "port": record["redis_port"],
        "clients": [{"name": "default", "db": 0}, {"name": "second", "db": 1}],
        "null_value_enabled": False,
        "connection_health_check_seconds": 0,
    }
    managed = {**cache, "resource_root": str(single), "run_id": target["run_id"]}
    redis = tmp_path / "redis.json"
    if entry == "database":
        script, args = "run-database-tests.ps1", ["-TargetsFile", str(targets)]
    elif entry == "inherited":
        env["DUSHAN_DATABASE_TEST_URLS"] = targets.read_text(encoding="utf-8")
        script, args = "run-tests.ps1", ["-Paths", "framework/starter_database"]
    else:
        script = "run-cache-tests.ps1"
        args = ["-RedisFile", str(redis), "-DatabaseTargets", str(targets)]
        env["DUSHAN_CACHE_TEST_REDIS"] = "overridden by file"
    locks.extend(single / f"locks/redis-db-{db}.lock" for db in (0, 1))
    env["EXPECTED_LOCKS"] = "|".join(map(str, locks))

    def launch(redis_target=managed):
        raw = json.dumps(redis_target)
        if entry == "cache":
            redis.write_text(raw, encoding="utf-8")
        else:
            env["DUSHAN_CACHE_TEST_REDIS"] = raw
        return _run_ps1(repo / "dushan-test" / script, [*args, "-Python", str(fake)], env, repo)

    def resolve_cache():
        published = cache_fixtures.load_redis_target(log.read_text(encoding="utf-8"))
        monkeypatch.setattr(cache_fixtures, "REDIS_TARGET", published)
        root = config_dir(cache_fixtures.app_values(cache_fixtures.redis_values()))
        return ConfigProvider.resolve_model(
            BootstrapConfigProvider.load(root, environ={}), CacheSettings
        )

    completed = launch()
    assert completed.returncode == 17, completed.stderr
    settings = resolve_cache()
    assert settings == cache_fixtures.cache_settings()
    assert [(client.name, client.db) for client in settings.clients] == [
        ("default", 0),
        ("second", 1),
    ]
    assert json.loads(log.read_bytes()) == cache
    assert launch({**managed, "unknown_cache_option": False}).returncode == 17
    with pytest.raises(BootstrapConfigError, match=r"config\.models\.cache\.unknown_cache_option"):
        resolve_cache()
    log.unlink()
    if entry == "cache":
        unused = repo / "Temp/unused"
        unused.mkdir()
        for invalid, reason in (
            ({**cache, "run_id": target["run_id"]}, "MISSING_ROOT"),
            ({**cache, "resource_root": str(unused)}, "STALE_RUN"),
            ({**managed, "run_id": uuid4().hex}, "STALE_RUN"),
            ({**managed, "port": 33334}, "TARGET_MISMATCH"),
            ({**managed, "clients": [{"name": "default", "db": 2}]}, "INVALID_DB"),
        ):
            blocked = launch(invalid)
            assert blocked.returncode != 0 and reason in blocked.stderr
            assert not log.exists()
        assert not (unused / "lifecycle.lock").exists()
    with (single / "lifecycle.lock").open("r+b"):
        blocked = launch()
        assert blocked.returncode != 0 and "LOCK_BUSY" in blocked.stderr
        assert not log.exists()
    with locks[1].open("r+b"):
        blocked = launch()
        assert blocked.returncode != 0 and "LOCK_BUSY" in blocked.stderr
        assert not log.exists()
    published.write_text(json.dumps([{**pg, "run_id": uuid4().hex}]), encoding="utf-8")
    rejected = launch()
    assert rejected.returncode != 0 and "STALE_RUN" in rejected.stderr
    assert not log.exists()
    published.write_text(json.dumps([pg]), encoding="utf-8")
    assert launch().returncode == 17

    log.unlink()
    other = {**target, "url": target["url"].replace("33331", "33335")}
    if entry != "inherited":
        env["DUSHAN_DATABASE_TEST_URLS"] = json.dumps([other])

    def publish(rows):
        if entry == "inherited":
            env["DUSHAN_DATABASE_TEST_URLS"] = json.dumps(rows)
        else:
            targets.write_text(json.dumps(rows), encoding="utf-8")

    def reject(reason):
        blocked = launch()
        assert not log.exists(), f"started child despite {reason}"
        assert blocked.returncode != 0 and reason in blocked.stderr
        for lock in locks:
            with lock.open("r+b"):
                pass

    if entry == "database":
        publish([target, target])
        reject("duplicate target")
        publish([pg, {k: v for k, v in target.items() if k != "resource_root"}])
        reject("MISSING_ROOT")
        publish([target, pg])
    if entry == "inherited":
        env["DUSHAN_SECURITY_MYSQL"] = json.dumps(target)
        del env["DUSHAN_DATABASE_TEST_URLS"]
        reject("SECURITY_TARGET_MISMATCH")
        publish([target, pg])
    env["DUSHAN_SECURITY_MYSQL"] = json.dumps(other)
    reject("SECURITY_TARGET_MISMATCH")
    if entry == "cache":
        for key, value in (
            ("name", "postgresql"),
            ("resource_root", str(multi)),
            ("run_id", uuid4().hex),
            ("instance_id", "different"),
        ):
            env["DUSHAN_SECURITY_MYSQL"] = json.dumps({**target, key: value})
            reject("SECURITY_TARGET_MISMATCH")
        env["DUSHAN_SECURITY_MYSQL"] = json.dumps([target])
        reject("SECURITY_TARGET_MISMATCH")
        env["DUSHAN_SECURITY_MYSQL"] = json.dumps(
            {key: value for key, value in target.items() if key != "resource_root"}
        )
        reject("SECURITY_TARGET_MISMATCH")
    env["DUSHAN_SECURITY_MYSQL"] = json.dumps({**target, "unverified": True})
    completed = launch()
    assert completed.returncode == 0, completed.stderr
    assert json.loads(log.with_suffix(".mysql").read_bytes()) == target
    for lock in locks:
        with lock.open("r+b"):
            pass


def test_direct_redis_target_accepts_only_independent_configuration(monkeypatch):
    external = {"host": "localhost", "port": 33332, "clients": [{"name": "default", "db": 0}]}
    monkeypatch.setenv("DUSHAN_CACHE_TEST_REDIS", json.dumps(external))
    assert cache_fixtures.load_redis_target() == external
    for keys in ({"run_id"}, {"resource_root"}, {"resource_root", "run_id"}):
        raw = json.dumps({**external, **dict.fromkeys(keys, uuid4().hex)})
        monkeypatch.setenv("DUSHAN_CACHE_TEST_REDIS", raw)
        with pytest.raises(ValueError, match="托管 Redis"):
            cache_fixtures.load_redis_target()


@pytest.mark.skipif(os.name != "nt", reason="入口脚本面向 Windows PowerShell")
def test_pytest_ini_and_run_scripts_enforce_coverage_inputs_exit_codes_and_temp_isolation(
    tmp_path, framework_env
):
    """核验默认入口含 deployment、坏参数/坏解释器/空报告拒绝以及任务输出受控隔离。"""
    parser = configparser.ConfigParser()
    parser.read(DUSHAN_TEST_DIR / "pytest.ini", encoding="utf-8")
    testpaths = [
        line.strip() for line in parser["pytest"]["testpaths"].splitlines() if line.strip()
    ]
    assert testpaths == [
        "server",
        "framework",
        "module_system",
        "module_infra",
        "module_member",
        "module_crm",
        "module_im",
        "deployment",
    ]

    fake_repo = _create_fake_repo(tmp_path)
    run_tests = fake_repo / "dushan-test/run-tests.ps1"
    run_cache = fake_repo / "dushan-test/run-cache-tests.ps1"
    run_db = fake_repo / "dushan-test/run-database-tests.ps1"

    compile_dir = tmp_path / "compile-py"
    compile_dir.mkdir()
    fake_py = tmp_path / "fake-python.exe"
    py_log = tmp_path / "fake-python.log"

    fake_python_cs = r"""
using System;
using System.IO;

public static class Program {
    public static int Main(string[] args) {
        string logPath = Environment.GetEnvironmentVariable("STUB_PY_LOG");
        if (!string.IsNullOrEmpty(logPath)) {
            File.WriteAllLines(logPath, args);
        }
        string mode = Environment.GetEnvironmentVariable("STUB_PY_MODE") ?? "ok_junit";
        string junitPath = "";
        for (int i = 0; i < args.Length; i++) {
            if (args[i] == "--junitxml" && i + 1 < args.Length) junitPath = args[++i];
            else if (args[i].StartsWith("--junitxml=")) junitPath = args[i].Substring("--junitxml=".Length);
        }
        if (mode == "ok_junit" && !string.IsNullOrEmpty(junitPath)) {
            Directory.CreateDirectory(Path.GetDirectoryName(junitPath));
            File.WriteAllText(junitPath, "<testsuites><testsuite tests=\"2\" failures=\"0\" errors=\"0\" skipped=\"0\"/></testsuites>");
            return 0;
        }
        if (mode == "zero_tests_junit" && !string.IsNullOrEmpty(junitPath)) {
            Directory.CreateDirectory(Path.GetDirectoryName(junitPath));
            File.WriteAllText(junitPath, "<testsuites><testsuite tests=\"0\" failures=\"0\" errors=\"0\" skipped=\"0\"/></testsuites>");
            return 0;
        }
        if (mode == "missing_junit") {
            return 0;
        }
        if (mode == "fail") {
            if (!string.IsNullOrEmpty(junitPath)) {
                Directory.CreateDirectory(Path.GetDirectoryName(junitPath));
                File.WriteAllText(junitPath, "<testsuites><testsuite tests=\"1\" failures=\"1\" errors=\"0\" skipped=\"0\"/></testsuites>");
            }
            return 1;
        }
        return 2;
    }
}
"""
    _compile_csharp_exe(fake_python_cs, fake_py, compile_dir)

    temp_root = fake_repo / "Temp/runner-out"
    other_cwd = tmp_path / "other-cwd"
    other_cwd.mkdir()
    base_env = dict(
        framework_env,
        TEMP=str(tmp_path),
        TMP=str(tmp_path),
        TMPDIR=str(tmp_path),
        STUB_PY_LOG=str(py_log),
        STUB_PY_MODE="ok_junit",
    )

    # 1. 从任意工作目录调用 run-tests.ps1 不传 -Paths：自动解析 pytest.ini 全部 6 个目录（含 deployment）。
    res_default = _run_ps1(
        run_tests,
        ["-Python", str(fake_py), "-TempRoot", str(temp_root)],
        base_env,
        other_cwd,
    )
    assert res_default.returncode == 0, res_default.stdout + res_default.stderr
    recorded_args = py_log.read_text(encoding="utf-8").splitlines()
    for name in testpaths:
        expected_dir = str((fake_repo / "dushan-test" / name).resolve())
        assert expected_dir in recorded_args, f"默认入口缺少 {expected_dir}：{recorded_args}"

    # 2. 显式空 -Paths、空 -Python、不存在解释器、非可执行文件：全部返回非零。
    res_empty_paths = _run_ps1(
        run_tests,
        ["-Python", str(fake_py), "-TempRoot", str(temp_root), "-Paths", ""],
        base_env,
        fake_repo,
    )
    assert res_empty_paths.returncode != 0

    non_exe = tmp_path / "not-a-python.txt"
    non_exe.write_text("plain text", encoding="utf-8")
    for bad_py in ("", str(tmp_path / "missing-python.exe"), str(non_exe)):
        res_bad_py = _run_ps1(
            run_tests,
            ["-Python", bad_py, "-TempRoot", str(temp_root)],
            base_env,
            fake_repo,
        )
        assert res_bad_py.returncode != 0, f"非法 -Python ({bad_py!r}) 必须失败"

    # 3. 进程退出 0 但未生成 JUnit XML，或 JUnit 报告 tests=0，或进程退出 1：均必须非零。
    for mode in ("missing_junit", "zero_tests_junit", "fail"):
        res_mode = _run_ps1(
            run_tests,
            ["-Python", str(fake_py), "-TempRoot", str(temp_root)],
            dict(base_env, STUB_PY_MODE=mode),
            fake_repo,
        )
        assert res_mode.returncode != 0, f"模式 {mode} 必须退出非零"

    # 4. 越界 -TempRoot（仓外目录、Temp 根自身、空串）：全部拒绝。
    for bad_temp in (str(tmp_path / "outside-temp"), str(fake_repo / "Temp"), ""):
        res_bad_temp = _run_ps1(
            run_tests,
            ["-Python", str(fake_py), "-TempRoot", bad_temp],
            base_env,
            fake_repo,
        )
        assert res_bad_temp.returncode != 0, f"越界 TempRoot ({bad_temp!r}) 必须拒绝"

    # 5. run-database-tests.ps1：拒绝空清单、非数组、sqlite URL、方言/协议不匹配、重复目标、空 -Python；接受合法目标。
    address = {"name": "postgresql", "url": "postgresql+asyncpg://u:p@127.0.0.1:35432/db"}
    target = {**address, "run_id": uuid4().hex, "instance_id": "123456"}
    bad_targets_cases = [
        ("unowned.json", json.dumps([address])),
        ("empty-array.json", "[]"),
        ("obj.json", "{}"),
        (
            "sqlite.json",
            json.dumps([{"name": "postgresql", "url": "sqlite+aiosqlite:///tmp.db"}]),
        ),
        (
            "mismatch.json",
            json.dumps([{"name": "postgresql", "url": "mysql+aiomysql://u:p@127.0.0.1:3306/db"}]),
        ),
        ("dup.json", json.dumps([target, target])),
    ]
    for fname, body in bad_targets_cases:
        f = tmp_path / fname
        f.write_text(body, encoding="utf-8")
        res = _run_ps1(
            run_db,
            ["-TargetsFile", str(f), "-Python", str(fake_py), "-TempRoot", str(temp_root)],
            base_env,
            fake_repo,
        )
        assert res.returncode != 0, f"非法外部库清单 {fname} 必须拒绝"

    valid_targets = tmp_path / "valid-targets.json"
    valid_targets.write_text(json.dumps([target]), encoding="utf-8")
    res_db_empty_py = _run_ps1(
        run_db,
        ["-TargetsFile", str(valid_targets), "-Python", "", "-TempRoot", str(temp_root)],
        base_env,
        fake_repo,
    )
    assert res_db_empty_py.returncode != 0

    res_db_ok = _run_ps1(
        run_db,
        ["-TargetsFile", str(valid_targets), "-Python", str(fake_py), "-TempRoot", str(temp_root)],
        base_env,
        fake_repo,
    )
    assert res_db_ok.returncode == 0, res_db_ok.stdout + res_db_ok.stderr

    # 6. run-cache-tests.ps1：拒绝坏 Redis 清单与显式空 -DatabaseTargets；接受合法清单。
    bad_redis = tmp_path / "bad-redis.json"
    bad_redis.write_text(json.dumps({"host": "127.0.0.1"}), encoding="utf-8")
    res_bad_redis = _run_ps1(
        run_cache,
        ["-RedisFile", str(bad_redis), "-Python", str(fake_py), "-TempRoot", str(temp_root)],
        base_env,
        fake_repo,
    )
    assert res_bad_redis.returncode != 0

    valid_redis = tmp_path / "valid-redis.json"
    valid_redis.write_text(
        json.dumps({"host": "127.0.0.1", "port": 39999, "clients": [{"name": "default", "db": 0}]}),
        encoding="utf-8",
    )
    res_cache_empty_db = _run_ps1(
        run_cache,
        [
            "-RedisFile",
            str(valid_redis),
            "-DatabaseTargets",
            "",
            "-Python",
            str(fake_py),
            "-TempRoot",
            str(temp_root),
        ],
        base_env,
        fake_repo,
    )
    assert res_cache_empty_db.returncode != 0

    res_cache_ok = _run_ps1(
        run_cache,
        ["-RedisFile", str(valid_redis), "-Python", str(fake_py), "-TempRoot", str(temp_root)],
        base_env,
        fake_repo,
    )
    assert res_cache_ok.returncode == 0, res_cache_ok.stdout + res_cache_ok.stderr


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
@pytest.mark.parametrize("entry", ["stop", "rollback"])
def test_mysql_shutdown_stays_on_verified_session_when_port_changes(tmp_path, entry):
    """只运行脚本的停止函数和回滚分支，用内存记录器模拟 A 核验后端口被 B 接管。"""
    script = tmp_path / "session.ps1"
    script.write_text(
        r"""
param($source, $entry)
Set-StrictMode -Version Latest
$utf8NoBom = [Text.UTF8Encoding]::new($false)
$names = @('Normalize-ServerPath', 'Get-RemainingTimeoutSeconds', 'Format-ProcessArgument',
    'Join-ProcessArguments', 'Stop-ResourceOperation', 'Invoke-ManagedCommand',
    'Parse-MysqlAdminVariables', 'Get-LiveMysqlIdentity', 'Test-LiveMysqlIdentityForStop',
    'Invoke-MysqlShutdown', 'Stop-TrackedService')
foreach ($file in @('resource-common.ps1', 'test-resources.ps1')) {
    $tree = [Management.Automation.Language.Parser]::ParseFile((Join-Path $source $file), [ref]$null, [ref]$null)
    foreach ($fn in $tree.FindAll({param($node)
        $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -in $names
    }, $true)) {
        $code = $fn.Extent.Text.Replace('[System.Diagnostics.Process]$Process', '[object]$Process')
        if ($fn.Name -eq 'Invoke-ManagedCommand') {
            if (!$code.Contains('[System.Diagnostics.Process]::new()')) { throw 'unexpected process factory' }
            $code = $code.Replace('[System.Diagnostics.Process]::new()', '$script:client')
        }
        Invoke-Expression $code
    }
}
$rollback = $tree.Find({param($node)
    $node -is [Management.Automation.Language.IfStatementAst] -and
    $node.Clauses[0].Item1.Extent.Text -eq '$null -ne $mysqlProc' -and
    $node.Extent.Text.Contains('Invoke-MysqlShutdown')
}, $true).Extent.Text
$tmpDir = $mysqlRoot = $PSScriptRoot
$mysqlDataDir = Join-Path $tmpDir 'data'
$mysqlInternalPidFile = Join-Path $tmpDir 'server.pid'
$mysqlPidFile = Join-Path $tmpDir 'tracked.pid'
$mysqlBins = @{MysqlClient = Join-Path $tmpDir 'mysql.exe'; MysqlAdmin = Join-Path $tmpDir 'mysqladmin.exe'}
$mysqlPort = 12345
$uuid = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
function Test-Path($LiteralPath, $PathType) { return $LiteralPath -ne $mysqlPidFile }
function Get-TrackedProcess {
    return @{ State='running'; Record=@{run_id='run'; port=$mysqlPort}; Process=$mysqlProc
        Pid=41; ExecutablePath=(Join-Path $tmpDir 'mysqld.exe') }
}
function Stop-Process { $events.Add('pid-kill'); $mysqlProc.HasExited = $true }
function Start-ManagedProcess($Arguments) {
    $events.Add("$($Arguments[-1])/$peer")
    if ($Arguments[-1] -eq 'variables') {
        $script:peer = 'B'
        return @{ ExitCode=0; StdOut=(@("| datadir | $mysqlDataDir |", "| port | $mysqlPort |",
            "| server_uuid | $uuid |", "| pid_file | $mysqlInternalPidFile |") -join "`n") }
    }
    return @{ ExitCode=1 }
}

foreach ($case in @('switch', 'lost', 'ok', 'foreign', 'data', 'rel_data', 'port', 'pid',
                    'empty', 'unreachable', 'exited', 'early')) {
    if ($case -eq 'early' -and $entry -eq 'stop') { continue }
    $script:peer = 'A'
    $events = [Collections.Generic.List[string]]::new()
    $mysqlIdentity = if ($case -ne 'early') { @{ServerUuid=$uuid} }
    $mysqlProc = [pscustomobject]@{ HasExited=$false; Id=41; Handle=1 }
    $mysqlProc | Add-Member ScriptMethod Dispose {}
    $mysqlProc | Add-Member ScriptMethod Kill { $events.Add('handle-kill'); $this.HasExited=$true }
    $mysqlProc | Add-Member ScriptMethod WaitForExit { return $this.HasExited }
    $fields = @("$mysqlDataDir\", "$mysqlPort", $uuid, $mysqlInternalPidFile)
    switch ($case) {
        'ok' { $fields[0] = $mysqlDataDir.ToUpperInvariant().Replace('\','/') }
        'foreign' { $fields[2] = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb' }
        'data' { $fields[0] = "$mysqlDataDir-other" }
        'rel_data' { $fields[0] = 'data' }
        'port' { $fields[1] = '12346' }
        'pid' { $fields[3] = "$mysqlInternalPidFile-other" }
    }
    $response = if ($case -in @('empty', 'unreachable')) { '' } else { $fields -join "`t" }
    $client = [pscustomobject]@{
        StartInfo=$null; HasExited=$true; ExitCode=[int]($case -in @('switch', 'unreachable')); Peer=$null
        StandardInput=[IO.StringWriter]::new(); StandardError=[IO.StringReader]::new('')
        StandardOutput=[pscustomobject]@{}
    }
    $client | Add-Member ScriptMethod Start {
        $this.Peer = $script:peer
        $events.Add("connect/$($this.Peer)")
        if ($this.StartInfo.FileName -ne $mysqlBins.MysqlClient) { $events.Add('wrong-client') }
        if ($this.StartInfo.Arguments -notmatch '--unbuffered') { $events.Add('buffered') }
        return $true
    }
    $client.StandardOutput | Add-Member ScriptMethod ReadLineAsync {
        $query = $client.StandardInput.ToString().Trim()
        if ($query -cne 'SELECT @@datadir, @@port, @@server_uuid, @@pid_file;') { $events.Add('wrong-query') }
        $events.Add("verify/$($client.Peer)")
        if ($case -eq 'switch') { $script:peer = 'B' }
        if ($case -eq 'exited') { $mysqlProc.HasExited = $true }
        return [IO.StringReader]::new($response).ReadLineAsync()
    }
    $client.StandardOutput | Add-Member ScriptMethod ReadToEndAsync {
        return [IO.StringReader]::new('').ReadToEndAsync()
    }
    $client | Add-Member ScriptMethod WaitForExit {
        if ($case -eq 'lost') { return $false }
        if ($case -in @('ok', 'switch')) { $mysqlProc.HasExited = $true }
        return $true
    }
    $client | Add-Member ScriptMethod Dispose {
        $target = $this.Peer
        if ($this.StartInfo.Arguments -notmatch '--skip-reconnect') { $target = $script:peer }
        foreach ($line in ($this.StandardInput.ToString() -split "`r?`n")) {
            if ($line -eq 'SHUTDOWN;') { $events.Add("shutdown/$target") }
            elseif ($line -and $line -notmatch '^SELECT ') { $events.Add('unexpected-input') }
        }
        $events.Add('disposed')
    }
    $messages = & {
        try {
            if ($entry -eq 'stop') {
                Stop-TrackedService -Label mysql -PidFile $mysqlPidFile -ExpectedService mysql `
                    -ExpectedRunId run -GracefulMysql -ExpectedMysqlUuid $uuid `
                    -StopDeadline ([DateTime]::UtcNow.AddSeconds(10))
            } else {
                Invoke-Expression $rollback
            }
        } catch { $_.Exception.Message }
    } 3>&1
    @{case=$case; trace=$events.ToArray(); result=($messages -join ' ')} | ConvertTo-Json -Compress
}
""",
        encoding="ascii",
    )
    result = _run_ps1(
        script, [str(TEST_RESOURCES_DIR), entry], dict(os.environ), tmp_path, timeout=20
    )
    assert result.returncode == 0, result.stderr
    cases = {row["case"]: row for row in map(json.loads, result.stdout.splitlines())}
    switched = cases["switch"]["trace"]
    assert switched.count("shutdown/B") == 0, switched
    verified = ["connect/A", "verify/A", "shutdown/A", "disposed"]
    assert switched == verified
    assert "RESULT_UNKNOWN" in cases["switch"]["result"]
    assert cases["lost"]["trace"] == [*verified, "handle-kill"]
    assert "RESULT_UNKNOWN" in cases["lost"]["result"]
    assert cases["unreachable"]["trace"] == ["connect/A", "verify/A", "disposed", "handle-kill"]
    assert "UNREACHABLE" in cases["unreachable"]["result"]
    assert cases["ok"]["trace"] == verified
    assert cases["exited"]["trace"] == ["connect/A", "verify/A", "disposed"]
    for case, reason in (
        ("foreign", "UUID_MISMATCH"),
        ("data", "DATADIR_MISMATCH"),
        ("rel_data", "DATADIR_MISMATCH"),
        ("port", "PORT_MISMATCH"),
        ("pid", "PID_FILE_MISMATCH"),
        ("empty", "INVALID_FIELDS"),
    ):
        expected = ["connect/A", "verify/A", "disposed"]
        if entry == "rollback":
            expected.append("handle-kill")
        else:
            assert reason in cases[case]["result"]
        assert cases[case]["trace"] == expected
    if entry == "rollback":
        assert cases["early"]["trace"] == ["handle-kill"]


@pytest.mark.skipif(os.name != "nt", reason="test-resources.ps1 面向 Windows PowerShell")
def test_test_resources_ps1_enforces_total_timeout_and_declares_process_runtime_type(tmp_path):
    """探针挂起时总超时必须中止并回滚已启服务且不发布清单；正常启动清单声明本地进程类型。"""
    fake_repo = _create_fake_repo(tmp_path)
    script = fake_repo / "dushan-test/tools/test-resources/test-resources.ps1"
    bin_dir = tmp_path / "bins"
    compile_dir = tmp_path / "compile"
    bin_dir.mkdir()
    compile_dir.mkdir()

    mysqld_cs = r"""
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;

public static class Program {
    public static int Main(string[] args) {
        bool initOnly = false;
        string datadir = "", pidFile = "";
        int port = 0;
        foreach (string arg in args) {
            if (arg == "--initialize-insecure") initOnly = true;
            else if (arg.StartsWith("--datadir=")) datadir = arg.Substring("--datadir=".Length);
            else if (arg.StartsWith("--pid-file=")) pidFile = arg.Substring("--pid-file=".Length);
            else if (arg.StartsWith("--port=")) port = int.Parse(arg.Substring("--port=".Length));
        }
        if (initOnly) {
            Directory.CreateDirectory(datadir);
            File.WriteAllText(Path.Combine(datadir, "mysql.ibd"), "ok");
            File.WriteAllText(Path.Combine(datadir, "uuid.txt"), Guid.NewGuid().ToString());
            return 0;
        }
        string uuid = File.ReadAllText(Path.Combine(datadir, "uuid.txt")).Trim();
        Directory.CreateDirectory(Path.GetDirectoryName(pidFile));
        File.WriteAllText(pidFile, System.Diagnostics.Process.GetCurrentProcess().Id.ToString());
        TcpListener listener = new TcpListener(IPAddress.Loopback, port);
        listener.Start();
        bool running = true;
        while (running) {
            using (TcpClient client = listener.AcceptTcpClient())
            using (NetworkStream stream = client.GetStream())
            using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
            using (StreamWriter writer = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush = true }) {
                string cmd = reader.ReadLine();
                if (cmd == "PING") writer.WriteLine("ALIVE");
                else if (cmd == "VARIABLES") {
                    writer.WriteLine("| datadir | " + datadir + "\\ |");
                    writer.WriteLine("| port | " + port + " |");
                    writer.WriteLine("| server_uuid | " + uuid + " |");
                    writer.WriteLine("| pid_file | " + pidFile + " |");
                    writer.WriteLine("END");
                } else if (cmd == "SELECT @@datadir, @@port, @@server_uuid, @@pid_file;") {
                    writer.WriteLine(datadir + "\\\t" + port + "\t" + uuid + "\t" + pidFile);
                    if (reader.ReadLine() == "SHUTDOWN;") {
                        writer.WriteLine("OK");
                        running = false;
                    }
                }
            }
        }
        listener.Stop();
        return 0;
    }
}
"""
    mysqladmin_cs = r"""
using System;
using System.IO;
using System.Net.Sockets;
using System.Text;

public static class Program {
    public static int Main(string[] args) {
        int port = 0;
        string cmd = "";
        for (int i = 0; i < args.Length; i++) {
            if (args[i] == "-P" && i + 1 < args.Length) port = int.Parse(args[++i]);
            else if (args[i] == "ping" || args[i] == "variables") cmd = args[i];
        }
        if (Array.IndexOf(args, "--skip-reconnect") >= 0 && Array.IndexOf(args, "--unbuffered") < 0) {
            string sql = Console.In.ReadToEnd();
            string uuid = File.ReadAllText(Path.Combine("data", "uuid.txt")).Trim();
            string run = System.Text.RegularExpressions.Regex.Match(sql, @"VALUES \('([a-f0-9]{32})', @@server_uuid\)").Groups[1].Value;
            if (run.Length != 32 || !sql.Contains("@@server_uuid = '" + uuid + "'")
                || !sql.Contains("INSERT INTO mysql.dushan_test_run")
                || !sql.Contains("FROM dushan_test_" + run + ".dushan_test_run")) return 2;
            File.WriteAllText(run + ".sql", sql);
            string row = run + "\t" + uuid + "\t" + uuid;
            Console.WriteLine(row);
            if (Environment.GetEnvironmentVariable("STUB_DUPLICATE") == "1") Console.WriteLine(row);
            return 0;
        }
        try {
            using (TcpClient client = new TcpClient("127.0.0.1", port))
            using (NetworkStream stream = client.GetStream())
            using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
            using (StreamWriter writer = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush = true }) {
                if (Array.IndexOf(args, "--unbuffered") >= 0) {
                    if (Array.IndexOf(args, "--skip-reconnect") < 0) return 2;
                    writer.WriteLine(Console.ReadLine());
                    Console.WriteLine(reader.ReadLine());
                    Console.Out.Flush();
                    if (Console.ReadLine() != "SHUTDOWN;") return 2;
                    writer.WriteLine("SHUTDOWN;");
                    return reader.ReadLine() == "OK" ? 0 : 1;
                }
                writer.WriteLine(cmd.ToUpperInvariant());
                if (cmd == "ping") { return reader.ReadLine() == "ALIVE" ? 0 : 1; }
                if (cmd == "variables") {
                    string line;
                    while ((line = reader.ReadLine()) != null && line != "END") Console.WriteLine(line);
                    return 0;
                }
            }
        } catch { return 1; }
        return 1;
    }
}
"""
    redis_server_cs = r"""
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;

public static class Program {
    public static int Main(string[] args) {
        int port = 0;
        string dir = "";
        foreach (string raw in File.ReadAllLines(args[0])) {
            string line = raw.Trim();
            if (line.StartsWith("port ")) port = int.Parse(line.Substring(5).Trim());
            else if (line.StartsWith("dir ")) dir = line.Substring(4).Trim().Trim('"');
        }
        string runId = Guid.NewGuid().ToString("N") + "12345678";
        int pid = System.Diagnostics.Process.GetCurrentProcess().Id;
        TcpListener listener = new TcpListener(IPAddress.Loopback, port);
        listener.Start();
        while (true) {
            using (TcpClient client = listener.AcceptTcpClient())
            using (NetworkStream stream = client.GetStream())
            using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
            using (StreamWriter writer = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush = true }) {
                string cmd = reader.ReadLine();
                if (cmd == "PING") writer.WriteLine("PONG");
                else if (cmd == "CONFIG GET dir") { writer.WriteLine("dir"); writer.WriteLine(dir); writer.WriteLine("END"); }
                else if (cmd == "INFO server") {
                    writer.WriteLine("run_id:" + runId);
                    writer.WriteLine("process_id:" + pid);
                    writer.WriteLine("tcp_port:" + port);
                    writer.WriteLine("END");
                }
            }
        }
    }
}
"""
    redis_cli_cs = r"""
using System;
using System.IO;
using System.Net.Sockets;
using System.Text;
using System.Threading;

public static class Program {
    public static int Main(string[] args) {
        if (Environment.GetEnvironmentVariable("STUB_REDIS_CLI_HANG") == "1") {
            Thread.Sleep(60000);
            return 1;
        }
        int port = 0;
        string cmd = "";
        for (int i = 0; i < args.Length; i++) {
            if (args[i] == "-p" && i + 1 < args.Length) port = int.Parse(args[++i]);
            else if (args[i] == "PING") { cmd = "PING"; break; }
            else if (args[i] == "CONFIG" && i + 2 < args.Length) { cmd = "CONFIG GET dir"; break; }
            else if (args[i] == "INFO" && i + 1 < args.Length) { cmd = "INFO server"; break; }
        }
        try {
            using (TcpClient client = new TcpClient("127.0.0.1", port))
            using (NetworkStream stream = client.GetStream())
            using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
            using (StreamWriter writer = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush = true }) {
                writer.WriteLine(cmd);
                if (cmd == "PING") { Console.WriteLine(reader.ReadLine()); return 0; }
                string line;
                while ((line = reader.ReadLine()) != null && line != "END") Console.WriteLine(line);
                return 0;
            }
        } catch { return 1; }
    }
}
"""
    _compile_csharp_exe(mysqld_cs, bin_dir / "mysqld.exe", compile_dir)
    _compile_csharp_exe(mysqladmin_cs, bin_dir / "mysqladmin.exe", compile_dir)
    shutil.copy2(bin_dir / "mysqladmin.exe", bin_dir / "mysql.exe")
    _compile_csharp_exe(redis_server_cs, bin_dir / "redis-server.exe", compile_dir)
    _compile_csharp_exe(redis_cli_cs, bin_dir / "redis-cli.exe", compile_dir)

    base_env = dict(os.environ, TEMP=str(tmp_path), TMP=str(tmp_path), TMPDIR=str(tmp_path))

    # 1. 探针挂起时总超时（3 秒）中止，自动回收本次启动的 MySQL 与 Redis，无 resources.json。
    hang_root = fake_repo / "Temp/timeout-case"
    m_port = _find_free_port()
    r_port = _find_free_port({m_port})
    started_at = time.monotonic()
    hang_res = _run_ps1(
        script,
        [
            "-Action",
            "start",
            "-ResourceRoot",
            str(hang_root),
            "-MysqlBin",
            str(bin_dir),
            "-RedisServer",
            str(bin_dir),
            "-MysqlPort",
            str(m_port),
            "-RedisPort",
            str(r_port),
            "-StartupTimeoutSeconds",
            "3",
        ],
        dict(base_env, STUB_REDIS_CLI_HANG="1"),
        fake_repo,
        timeout=30,
    )
    elapsed = time.monotonic() - started_at
    assert hang_res.returncode != 0
    assert elapsed < 20.0, f"总超时未贯穿探针，实际耗时 {elapsed:.1f}s"
    assert not (hang_root / "resources.json").exists()
    assert not (hang_root / "pids/mysql.pid").exists()
    assert not (hang_root / "pids/redis.pid").exists()
    assert _is_port_free(m_port) and _is_port_free(r_port)

    # 2. 正常启动清单须显式标明 mysql_runtime_type / redis_runtime_type = process。
    ok_root = fake_repo / "Temp/runtime-type-case"
    m2 = _find_free_port()
    r2 = _find_free_port({m2})
    try:
        ok_res = _run_ps1(
            script,
            [
                "-Action",
                "start",
                "-ResourceRoot",
                str(ok_root),
                "-MysqlBin",
                str(bin_dir),
                "-RedisServer",
                str(bin_dir),
                "-MysqlPort",
                str(m2),
                "-RedisPort",
                str(r2),
            ],
            base_env,
            fake_repo,
        )
        assert ok_res.returncode == 0, ok_res.stdout + ok_res.stderr
        manifest = json.loads((ok_root / "resources.json").read_text(encoding="utf-8"))
        assert manifest["mysql_runtime_type"] == "process"
        assert manifest["redis_runtime_type"] == "process"
        assert "redis_container" not in manifest
        (target,) = manifest["database_test_urls"]
        assert target["instance_id"] == manifest["mysql_server_uuid"] == manifest["instance_id"]
        assert target["run_id"] == manifest["run_id"]
        assert target["resource_root"] == manifest["resource_root"]
        assert target["name"] == "mysql"
        assert target["url"] == (
            f"mysql+aiomysql://root@127.0.0.1:{m2}/dushan_test_{target['run_id']}?charset=utf8mb4"
        )
        assert database_fixtures.load_database_targets(json.dumps([target]))[1] == target

        # 用客户端实际收到的视图查询验证目录复用后旧库不暴露下一轮标记。
        sql = (ok_root / "mysql" / f"{target['run_id']}.sql").read_text(encoding="utf-8")
        query = re.search(r"CREATE VIEW \w+\.dushan_test_run AS ([^;]+);", sql).group(1)
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("ATTACH DATABASE ':memory:' AS mysql")
            db.execute("CREATE TABLE mysql.dushan_test_run (run_id TEXT, instance_id TEXT)")
            row = (target["run_id"], target["instance_id"])
            db.execute("INSERT INTO mysql.dushan_test_run VALUES (?, ?)", row)
            assert db.execute(query).fetchall() == [row]
            db.execute("UPDATE mysql.dushan_test_run SET run_id = ?", (uuid4().hex,))
            assert db.execute(query).fetchall() == []
    finally:
        _run_ps1(script, ["-Action", "stop", "-ResourceRoot", str(ok_root)], base_env, fake_repo)

    duplicate = _run_ps1(
        script,
        [
            "-Action",
            "start",
            "-ResourceRoot",
            str(ok_root),
            "-MysqlBin",
            str(bin_dir),
            "-RedisServer",
            str(bin_dir),
            "-MysqlPort",
            str(m2),
            "-RedisPort",
            str(r2),
        ],
        dict(base_env, STUB_DUPLICATE="1"),
        fake_repo,
    )
    assert duplicate.returncode != 0 and "mysql marker MISMATCH" in duplicate.stderr
    assert not (ok_root / "resources.json").exists()
    assert _is_port_free(m2) and _is_port_free(r2)


@pytest.mark.skipif(os.name != "nt", reason="multidb-resources.ps1 面向 Windows PowerShell")
def test_multidb_resources_ps1_subset_partial_readiness_timeout_and_tidb_client(tmp_path):
    """核验多库脚本按请求子集导出、拒绝部分就绪复用、总超时回滚与 TiDB 客户端前置校验。"""
    fake_repo = _create_fake_repo(tmp_path)
    script = fake_repo / "dushan-test/tools/test-resources/multidb-resources.ps1"
    wsl_bin = tmp_path / "fake-wsl"
    mysql_bin = tmp_path / "fake-mysql"
    compile_dir = tmp_path / "compile-multidb"
    state_dir = tmp_path / "docker-state"
    for d in (wsl_bin, mysql_bin, compile_dir, state_dir):
        d.mkdir(parents=True)

    wsl_cs = r"""
using System;
using System.IO;
using System.Threading;

public static class Program {
    public static int Main(string[] args) {
        string stateDir = Environment.GetEnvironmentVariable("STUB_DOCKER_STATE_DIR");
        Directory.CreateDirectory(stateDir);
        File.AppendAllText(Path.Combine(stateDir, "invocations.log"), "call\n");
        int idx = 0;
        while (idx < args.Length && args[idx] != "systemctl" && args[idx] != "docker") idx++;
        if (idx >= args.Length) return 1;
        if (args[idx] == "systemctl") { Console.WriteLine("active"); return 0; }
        idx++;
        if (idx + 1 < args.Length && args[idx] == "--config") idx += 2;
        string sub = args[idx++];
        if (sub == "inspect") {
            string reference = args[args.Length - 1];
            string recordFile = FindContainerFile(stateDir, reference);
            if (recordFile == null) { Console.Error.WriteLine("No such object: " + reference); return 1; }
            string record = File.ReadAllText(recordFile).Trim();
            if (Array.IndexOf(args, "{{.Config.Hostname}}") >= 0) {
                if (Environment.GetEnvironmentVariable("BOOT_MODE") != "no-proof")
                    Console.WriteLine(File.ReadAllText(Path.Combine(stateDir, "hostname")));
                return 0;
            }
            Console.WriteLine(record);
            return 0;
        }
        if (sub == "run") {
            string name = "", managed = "", scopeId = "", root = "", runId = "", db = "";
            for (int i = idx; i < args.Length; i++) {
                if (args[i] == "--name" && i + 1 < args.Length) name = args[++i];
                else if (args[i] == "--label" && i + 1 < args.Length) {
                    string kv = args[++i];
                    int eq = kv.IndexOf('=');
                    string k = kv.Substring(0, eq), v = kv.Substring(eq + 1);
                    if (k == "dushan.managed") managed = v;
                    else if (k == "dushan.scope_id") scopeId = v;
                    else if (k == "dushan.resource_root") root = v;
                    else if (k == "dushan.run_id") runId = v;
                    else if (k == "dushan.database") db = v;
                }
            }
            int host = Array.IndexOf(args, "--hostname");
            if (db == "tidb" && host >= 0)
                File.WriteAllText(Path.Combine(stateDir, "hostname"), args[host + 1]);
            string cid = Guid.NewGuid().ToString("N") + Guid.NewGuid().ToString("N");
            string line = string.Join("|", new[] { cid, "/" + name, "running", managed, scopeId, root, runId, db });
            File.WriteAllText(Path.Combine(stateDir, db + "-" + cid + ".container"), line);
            Console.WriteLine(cid);
            return 0;
        }
        if (sub == "exec") {
            if (Environment.GetEnvironmentVariable("STUB_EXEC_HANG") == "1") {
                Thread.Sleep(60000);
                return 1;
            }
            if (args[idx] == "-i") {
                string sql = Console.In.ReadToEnd();
                if (!sql.Contains("pg_control_system()")) return 2;
                string[] labels = File.ReadAllText(FindContainerFile(stateDir, args[idx+1])).Split('|');
                Console.WriteLine(sql.Contains("FROM dushan_test_run")
                    ? "DUSHAN:" + labels[6] + "|123456|" + labels[0] + "|" + labels[4] + "|123456"
                    : "DUSHAN:123456");
                return 0;
            }
            Console.WriteLine("ok");
            return 0;
        }
        if (sub == "rm") {
            string target = args[args.Length - 1];
            string recordFile = FindContainerFile(stateDir, target);
            if (recordFile != null) File.Delete(recordFile);
            return 0;
        }
        return 0;
    }

    private static string FindContainerFile(string stateDir, string reference) {
        foreach (string file in Directory.GetFiles(stateDir, "*.container")) {
            string[] parts = File.ReadAllText(file).Trim().Split('|');
            if (parts.Length >= 2 && (parts[0] == reference || parts[1].TrimStart('/') == reference)) return file;
        }
        return null;
    }
}
"""
    fake_mysql_cs = r"""
using System;
using System.IO;

public static class Program {
    public static int Main(string[] args) {
        string log = Environment.GetEnvironmentVariable("STUB_MYSQL_LOG");
        if (!string.IsNullOrEmpty(log)) {
            if (Array.IndexOf(args, "-D") == -1) {
                string state = Environment.GetEnvironmentVariable("STUB_DOCKER_STATE_DIR");
                string mode = Environment.GetEnvironmentVariable("BOOT_MODE");
                string name = Path.Combine(state, "hostname");
                string host = File.Exists(name) ? File.ReadAllText(name) : "old-host";
                int query = Array.IndexOf(args, "-e");
                bool probe = query >= 0;
                string first = probe ? args[query + 1] : Console.ReadLine();
                if (first.Contains("@@hostname") && first.Contains("@@server_uuid")) {
                    if (Array.IndexOf(args, "--skip-reconnect") < 0) return 3;
                    if (mode == "wrong" || (!probe && mode == "swapped")) host = "other-host";
                    string id = !probe && mode == "changed" ? "other-uuid" : "test-uuid";
                    File.AppendAllText(log, probe ? "probe\n" : "check\n");
                    Console.WriteLine(host + "|" + id);
                    Console.Out.Flush();
                }
                if (probe) return 0;
                string sql = first + "\n" + Console.In.ReadToEnd();
                if (sql.Contains("ALTER USER")) File.AppendAllText(log, "alter\n");
                if (sql.Contains("CREATE DATABASE")) File.AppendAllText(log, "create\n");
                if (!sql.Contains("ALTER USER") || !sql.Contains("CREATE DATABASE IF NOT EXISTS native")) return 1;
                sql = sql.Substring(sql.IndexOf("ALTER USER"));
                string secret = sql.Split('\'')[5];
                if (secret.Length < 20) return 1;
                File.WriteAllText(log + ".digest", Hash(secret));
                File.AppendAllText(log, "CREATE DATABASE IF NOT EXISTS native\n");
            }
            if (Array.IndexOf(args, "-D") >= 0) {
                string password = Environment.GetEnvironmentVariable("MYSQL_PWD");
                if (string.IsNullOrEmpty(password) || Hash(password) != File.ReadAllText(log + ".digest")) return 1;
                if (Array.IndexOf(args, "--skip-reconnect") >= 0) {
                    string sql = Console.In.ReadToEnd();
                    if (!sql.Contains("@@server_uuid")) return 2;
                    string state = Environment.GetEnvironmentVariable("STUB_DOCKER_STATE_DIR");
                    foreach (string file in Directory.GetFiles(state, "*.container")) {
                        string[] labels = File.ReadAllText(file).Split('|');
                        if (labels[7] != "tidb") continue;
                        if (sql.Contains("INSERT INTO dushan_test_run")) {
                            if (!sql.Contains("@@server_uuid = 'test-uuid'")) return 2;
                            File.AppendAllText(log, "write marker\n");
                        }
                        if (Environment.GetEnvironmentVariable("STUB_TIDB_SWITCH") == "1") {
                            Console.WriteLine("DUSHAN:other-uuid");
                            return 0;
                        }
                        Console.WriteLine(sql.Contains("FROM dushan_test_run")
                            ? "DUSHAN:" + labels[6] + "|test-uuid|" + labels[0] + "|" + labels[4] + "|test-uuid"
                            : "DUSHAN:test-uuid");
                    }
                }
            }
            File.AppendAllText(log, string.Join(" ", args) + "\n");
        }
        return 0;
    }
    private static string Hash(string text) {
        using (var hash = System.Security.Cryptography.SHA256.Create()) {
            return BitConverter.ToString(hash.ComputeHash(System.Text.Encoding.UTF8.GetBytes(text))).Replace("-", "");
        }
    }
}
"""
    _compile_csharp_exe(wsl_cs, wsl_bin / "wsl.exe", compile_dir)
    _compile_csharp_exe(fake_mysql_cs, mysql_bin / "mysql.exe", compile_dir)

    mysql_log = tmp_path / "mysql-invocations.log"
    env = dict(
        os.environ,
        PATH=str(wsl_bin) + os.pathsep + os.environ["PATH"],
        STUB_DOCKER_STATE_DIR=str(state_dir),
        STUB_MYSQL_LOG=str(mysql_log),
        TEMP=str(tmp_path),
        TMP=str(tmp_path),
        TMPDIR=str(tmp_path),
    )
    env.pop("DUSHAN_TEST_MYSQL_BIN", None)
    env.pop("DUSHAN_SYSTEM_RESOURCES", None)

    task_root = fake_repo / "Temp/multidb-contracts"
    task_root.mkdir(parents=True)

    # 1. 重复 -Databases 或 TiDB 缺 mysql.exe 时启动前直接拒绝，零 wsl 调用。
    dup_res = _run_ps1(
        script,
        [
            "-Action",
            "start",
            "-Databases",
            ("postgresql", "postgresql"),
            "-ResourceRoot",
            str(task_root),
        ],
        env,
        fake_repo,
    )
    assert dup_res.returncode != 0
    assert not (state_dir / "invocations.log").exists()

    tidb_no_client = _run_ps1(
        script,
        ["-Action", "start", "-Databases", "tidb", "-ResourceRoot", str(task_root)],
        env,
        fake_repo,
    )
    assert tidb_no_client.returncode != 0
    assert "mysql.exe" in (tidb_no_client.stderr + tidb_no_client.stdout)
    assert not (state_dir / "invocations.log").exists()

    # 2. 按请求子集导出 + TiDB 显式 -MysqlBin + 停止全部后撤销清单。
    db_ports = {"postgresql": 35432, "opengauss": 35433, "tidb": 34000}
    assert all(_is_port_free(p) for p in db_ports.values())
    stop_watcher = threading.Event()
    opened_sockets: dict[int, socket.socket] = {}
    watcher_errors: list[BaseException] = []

    def watch_ports():
        try:
            while not stop_watcher.is_set():
                # The fake daemon can remove a file immediately after enumeration.
                active_dbs = {p.name.partition("-")[0] for p in state_dir.glob("*.container")}
                for db_name, port in db_ports.items():
                    if db_name in active_dbs and port not in opened_sockets:
                        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                        sock.bind(("127.0.0.1", port))
                        sock.listen(5)
                        opened_sockets[port] = sock
                for db_name, port in list(db_ports.items()):
                    if db_name not in active_dbs and port in opened_sockets:
                        opened_sockets.pop(port).close()
                time.sleep(0.02)
        except Exception as exc:
            watcher_errors.append(exc)

    watcher = threading.Thread(target=watch_ports, daemon=True)
    watcher.start()
    try:
        pg_start = _run_ps1(
            script,
            ["-Action", "start", "-Databases", "postgresql", "-ResourceRoot", str(task_root)],
            env,
            fake_repo,
        )
        assert pg_start.returncode == 0, pg_start.stdout + pg_start.stderr
        pg_manifest = json.loads((task_root / "resources.json").read_text(encoding="utf-8"))
        assert [row["name"] for row in pg_manifest] == ["postgresql"]

        assert pg_manifest[0]["tool"] == "multidb"
        manifest_path = task_root / "resources.json"
        tracking_path = task_root / "containers.json"
        original = manifest_path.read_bytes()
        tracking = tracking_path.read_bytes()
        for key, value in (
            ("run_id", uuid4().hex),
            ("resource_root", str(tmp_path)),
            ("container_id", "1" * 64),
        ):
            invalid = json.dumps([{**pg_manifest[0], key: value}]).encode()
            manifest_path.write_bytes(invalid)
            refused = _run_ps1(
                script,
                ["-Action", "stop", "-Databases", "postgresql", "-ResourceRoot", str(task_root)],
                env,
                fake_repo,
            )
            assert refused.returncode != 0
            assert tracking_path.read_bytes() == tracking
            assert manifest_path.read_bytes() == invalid
        manifest_path.write_bytes(original)
        reuse = _run_ps1(
            script,
            ["-Action", "start", "-Databases", "postgresql", "-ResourceRoot", str(task_root)],
            env,
            fake_repo,
        )
        assert reuse.returncode == 0, reuse.stderr
        assert json.loads(manifest_path.read_bytes()) == pg_manifest

        # 仅请求 opengauss：清单必须只含 opengauss，不混入已运行的 postgresql。
        og_start = _run_ps1(
            script,
            ["-Action", "start", "-Databases", "opengauss", "-ResourceRoot", str(task_root)],
            env,
            fake_repo,
        )
        assert og_start.returncode == 0, og_start.stdout + og_start.stderr
        og_manifest = json.loads((task_root / "resources.json").read_text(encoding="utf-8"))
        assert [row["name"] for row in og_manifest] == ["opengauss"]

        # 停止 opengauss 后，原清单仅含 opengauss -> 撤销 resources.json（绝不写 []）。
        og_stop = _run_ps1(
            script,
            ["-Action", "stop", "-Databases", "opengauss", "-ResourceRoot", str(task_root)],
            env,
            fake_repo,
        )
        assert og_stop.returncode == 0, og_stop.stdout + og_stop.stderr
        assert not (task_root / "resources.json").exists()

        pg_before = {p.name: p.read_bytes() for p in state_dir.glob("*.container")}
        assert len(pg_before) == 1
        for mode in ("wrong", "swapped", "changed", "no-proof"):
            mysql_log.write_text("", encoding="utf-8")
            failed = _run_ps1(
                script,
                [
                    "-Action",
                    "start",
                    "-Databases",
                    "tidb",
                    "-ResourceRoot",
                    str(task_root),
                    "-MysqlBin",
                    str(mysql_bin),
                ],
                dict(env, BOOT_MODE=mode),
                fake_repo,
            )
            calls = mysql_log.read_text(encoding="utf-8").splitlines()
            assert not {"alter", "create", "write marker"}.intersection(calls), mode
            assert failed.returncode != 0 and "INVALID_INSTANCE" in failed.stderr
            if mode in ("swapped", "changed"):
                assert calls == ["probe", "check"]
            assert not manifest_path.exists()
            assert {p.name: p.read_bytes() for p in state_dir.glob("*.container")} == pg_before

        # 启动 TiDB（通过 -MysqlBin 传入假客户端）-> 建库与目标库复验均通过且清单只含 tidb。
        tidb_start = _run_ps1(
            script,
            [
                "-Action",
                "start",
                "-Databases",
                "tidb",
                "-ResourceRoot",
                str(task_root),
                "-MysqlBin",
                str(mysql_bin),
            ],
            env,
            fake_repo,
        )
        assert tidb_start.returncode == 0, tidb_start.stdout + tidb_start.stderr
        tidb_manifest = json.loads((task_root / "resources.json").read_text(encoding="utf-8"))
        assert [row["name"] for row in tidb_manifest] == ["tidb"]
        assert tidb_manifest[0]["instance_id"] == "test-uuid"
        mysql_calls = mysql_log.read_text(encoding="utf-8")
        assert "CREATE DATABASE IF NOT EXISTS native" in mysql_calls
        assert "-D native -e SELECT 1" in mysql_calls
        from sqlalchemy.engine import make_url

        password = make_url(tidb_manifest[0]["url"]).password
        assert password is not None and password not in mysql_calls
        digest = hashlib.sha256(password.encode()).hexdigest().upper()
        assert digest == Path(str(mysql_log) + ".digest").read_text(encoding="ascii")

        switched = _run_ps1(
            script,
            [
                "-Action",
                "start",
                "-Databases",
                "tidb",
                "-ResourceRoot",
                str(task_root),
                "-MysqlBin",
                str(mysql_bin),
            ],
            dict(env, STUB_TIDB_SWITCH="1"),
            fake_repo,
        )
        assert switched.returncode != 0 and "INVALID_INSTANCE" in switched.stderr
        assert not manifest_path.exists()

        # 重新发布两个在用目标，停止子集时保留另一目标的运行标识及连接信息。
        combined = _run_ps1(
            script,
            [
                "-Action",
                "start",
                "-Databases",
                ("postgresql", "tidb"),
                "-ResourceRoot",
                str(task_root),
                "-MysqlBin",
                str(mysql_bin),
            ],
            env,
            fake_repo,
        )
        assert combined.returncode == 0, combined.stderr
        assert json.loads(manifest_path.read_bytes()) == pg_manifest + tidb_manifest
        assert mysql_log.read_text(encoding="utf-8").count("write marker") == 2

        # 停止 postgresql 与 tidb。
        for db in ("postgresql", "tidb"):
            res = _run_ps1(
                script,
                ["-Action", "stop", "-Databases", db, "-ResourceRoot", str(task_root)],
                env,
                fake_repo,
            )
            assert res.returncode == 0, res.stdout + res.stderr
            if db == "postgresql":
                assert json.loads(manifest_path.read_bytes()) == tidb_manifest
        assert not (task_root / "resources.json").exists()

        # 3. 部分就绪容器（running 但 initialized=false）：start 拒绝复用且不发清单，status 非零，stop 清理。
        scope_id = hashlib.sha256(str(task_root).lower().encode("utf-8")).hexdigest()[:12]
        partial_cid = "9" * 64
        scoped_name = f"dushan-multidb-{scope_id}-postgresql"
        (state_dir / f"postgresql-{partial_cid}.container").write_text(
            f"{partial_cid}|/{scoped_name}|running|true|{scope_id}|{task_root}|99999999999999999999999999999999|postgresql",
            encoding="utf-8",
        )
        (task_root / "containers.json").write_text(
            json.dumps(
                {
                    "schema_version": 2,
                    "resource_root": str(task_root),
                    "scope_id": scope_id,
                    "tool": "multidb",
                    "containers": {
                        "postgresql": {
                            "name": scoped_name,
                            "container_id": partial_cid,
                            "run_id": "99999999999999999999999999999999",
                            "resource_root": str(task_root),
                            "scope_id": scope_id,
                            "database": "postgresql",
                            "port": 35432,
                            "url": "postgresql+asyncpg://postgres:p@127.0.0.1:35432/native",
                            "initialized": False,
                            "created_at_utc": "2026-12-13T00:00:00Z",
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        partial_start = _run_ps1(
            script,
            ["-Action", "start", "-Databases", "postgresql", "-ResourceRoot", str(task_root)],
            env,
            fake_repo,
        )
        assert partial_start.returncode != 0
        assert "running-uninitialized" in (partial_start.stderr + partial_start.stdout)
        assert not (task_root / "resources.json").exists()

        partial_status = _run_ps1(
            script,
            ["-Action", "status", "-Databases", "postgresql", "-ResourceRoot", str(task_root)],
            env,
            fake_repo,
        )
        assert partial_status.returncode != 0
        assert "running-uninitialized" in (partial_status.stderr + partial_status.stdout)

        partial_stop = _run_ps1(
            script,
            ["-Action", "stop", "-Databases", "postgresql", "-ResourceRoot", str(task_root)],
            env,
            fake_repo,
        )
        assert partial_stop.returncode == 0, partial_stop.stdout + partial_stop.stderr
        assert list(state_dir.glob("*.container")) == []

        # 4. 探测挂起受总超时约束：3 秒内超时失败并回滚容器，不留 resources.json。
        t0 = time.monotonic()
        hang_res = _run_ps1(
            script,
            [
                "-Action",
                "start",
                "-Databases",
                "postgresql",
                "-ResourceRoot",
                str(task_root),
                "-StartupTimeoutSeconds",
                "3",
            ],
            dict(env, STUB_EXEC_HANG="1"),
            fake_repo,
            timeout=30,
        )
        elapsed = time.monotonic() - t0
        assert hang_res.returncode != 0
        assert elapsed < 20.0, f"多库探测总超时未生效，耗时 {elapsed:.1f}s"
        assert not (task_root / "resources.json").exists()
        assert list(state_dir.glob("*.container")) == []
    finally:
        stop_watcher.set()
        watcher.join(timeout=5)
        for sock in opened_sockets.values():
            sock.close()
    assert not watcher.is_alive(), "后台端口守护线程未在 5 秒超时内退出"
    assert watcher_errors == [], f"后台端口守护线程捕获未预期异常：{watcher_errors!r}"


@pytest.mark.parametrize(
    ("dialect", "admin_db", "failure"),
    [
        ("mysql", "mysql", "instance"),
        ("postgresql", "postgres", "run"),
        ("mysql", "mysql", "create"),
        ("dm", "SYSDBA", "marker"),
        ("mysql", "mysql", "work"),
        ("postgresql", "postgres", "reconnect"),
        ("dm", "SYSDBA", "object"),
        ("mysql", "mysql", "import"),
    ],
)
def test_seed_database_requires_live_owner_before_create_import_and_drop(
    tmp_path, monkeypatch, dialect, admin_db, failure
):
    from unittest.mock import AsyncMock, MagicMock

    from sqlalchemy import create_engine

    spec = importlib.util.spec_from_file_location(
        "dialect_seeds", DUSHAN_TEST_DIR / "server/unit/test_sql_dialect_seeds.py"
    )
    seeds = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seeds)
    target = {
        "name": dialect,
        "url": f"{dialect}://SYSDBA@localhost/native",
        "resource_root": str(tmp_path),
        "lock_dir": str(tmp_path / "locks"),
        "run_id": "run_seed",
        "instance_id": "instance-a",
    }
    (tmp_path / "resources.json").write_text(json.dumps([target]), encoding="utf-8")
    monkeypatch.setenv("DUSHAN_BUSINESS_DATABASE_TARGETS", "offline")
    monkeypatch.setattr(seeds, "load_multidb_targets", lambda path: [target])
    monkeypatch.setattr(seeds, "build_isolated_database_name", lambda *a, **kw: "ISOLATED")
    stamp = hashlib.sha256(b"run_seed:ISOLATED").hexdigest()
    admin, work, tx = MagicMock(), MagicMock(), MagicMock()
    for engine in (admin, work, tx):
        engine.dispose = AsyncMock()
    engines = iter((admin, work, tx))
    monkeypatch.setattr(seeds, "create_async_engine", lambda *a, **kw: next(engines))
    create, cleanup = AsyncMock(), AsyncMock()
    admin.connect.side_effect = [
        MagicMock(__aenter__=AsyncMock(return_value=c)) for c in (create, cleanup)
    ]

    def verify(fn, target, *, database, owned_name=None):
        conn = MagicMock()
        wrong = failure == "instance" or (owned_name and failure == "reconnect")
        conn.exec_driver_sql.return_value.one.side_effect = [
            ("other" if wrong else "instance-a", admin_db),
            ("stale" if failure == "run" else "run_seed", "instance-a"),
        ]
        conn.exec_driver_sql.return_value.scalar_one.return_value = (
            "foreign" if failure == "object" else stamp
        )
        fn(conn, target, database=database, owned_name=owned_name)

    create.run_sync.side_effect = cleanup.run_sync.side_effect = verify
    if failure == "create":
        create.exec_driver_sql.side_effect = RuntimeError("collision")
    if failure == "marker":
        create.exec_driver_sql.side_effect = [None, RuntimeError("unmarked")]

    work.sync_engine = create_engine("sqlite://")
    tx.sync_engine = create_engine("sqlite://")
    checkout = MagicMock()
    checkout.exec_driver_sql.return_value.one.return_value = (
        "other" if failure == "work" else "instance-a",
        "ISOLATED",
    )
    checkout.exec_driver_sql.return_value.scalar_one.return_value = stamp
    connection = AsyncMock()
    connection.get_raw_connection.side_effect = RuntimeError("import interrupted")

    def enter(*args):
        work.sync_engine.dispatch.engine_connect(checkout)
        return connection

    work.connect.return_value.__aenter__.side_effect = enter
    expected = {"create": "collision", "marker": "unmarked", "import": "import interrupted"}
    if failure in expected:
        error = pytest.raises(RuntimeError, match=expected[failure])
    else:
        error = pytest.raises(ResourceOwnershipError)
    with error:
        seeds.TestSqlDialectSeeds.test_real_multidb_empty_load_schema_and_bootstrap_once()

    writes = [call.args[0] for call in create.exec_driver_sql.await_args_list]
    drops = [call.args[0] for call in cleanup.exec_driver_sql.await_args_list]
    if failure in {"instance", "run"}:
        assert writes == []
    elif failure != "create":
        assert "IF NOT EXISTS" not in writes[0]
        assert stamp in writes[1]
    if failure == "work":
        connection.get_raw_connection.assert_not_awaited()
        checkout.close.assert_called_once()
    if failure in {"work", "import"}:
        assert len(drops) == 1 and drops[0].startswith("DROP DATABASE")
    else:
        assert drops == []
    admin.dispose.assert_awaited_once()


def test_database_and_cache_fixtures_reject_malformed_targets_and_engine_mismatch(
    monkeypatch, tmp_path
):
    """核验外部数据库/Redis 目标解析拒绝空值、缺地址、错协议，且错误信息不泄露密码。"""
    monkeypatch.delenv("DUSHAN_DATABASE_TEST_URLS", raising=False)
    assert database_fixtures.load_database_targets() == [{"name": "sqlite", "url": None}]

    secret = "SuperSecretPwd987!"
    bad_payloads = [
        "",
        "[]",
        "{}",
        json.dumps([{"name": "oracle", "url": f"oracle+cx://{secret}@127.0.0.1:1521/db"}]),
        json.dumps([{"name": "postgresql", "url": ""}]),
        json.dumps([{"name": "postgresql", "url": "sqlite+aiosqlite:///test.db"}]),
        json.dumps(
            [{"name": "postgresql", "url": f"mysql+aiomysql://root:{secret}@127.0.0.1:3306/db"}]
        ),
        json.dumps(
            [
                {
                    "name": "postgresql",
                    "url": f"postgresql+asyncpg://u:{secret}@127.0.0.1:35432/db",
                },
                {
                    "name": "postgresql",
                    "url": f"postgresql+asyncpg://u:{secret}@127.0.0.1:35432/db",
                },
            ]
        ),
    ]
    for raw in bad_payloads:
        monkeypatch.setenv("DUSHAN_DATABASE_TEST_URLS", raw)
        with pytest.raises(ValueError) as exc_info:
            database_fixtures.load_database_targets()
        assert secret not in str(exc_info.value)

    valid_url = "postgresql+asyncpg://postgres:p@127.0.0.1:35432/native"
    monkeypatch.setenv(
        "DUSHAN_DATABASE_TEST_URLS",
        json.dumps([{"name": "postgresql", "url": valid_url}]),
    )
    with pytest.raises(ValueError, match="run_id"):
        database_fixtures.load_database_targets()
    target = {
        "name": "postgresql",
        "url": valid_url,
        "run_id": uuid4().hex,
        "instance_id": "123456",
    }
    monkeypatch.setenv("DUSHAN_DATABASE_TEST_URLS", json.dumps([target]))
    assert database_fixtures.load_database_targets() == [{"name": "sqlite", "url": None}, target]
    with pytest.raises(ValueError, match="名称重复"):
        database_fixtures.load_database_targets(json.dumps([target, target]))

    sqlite_file = tmp_path / "case.sqlite"
    assert (
        database_fixtures.resolve_database_target_url({"name": "sqlite", "url": None}, sqlite_file)
        == f"sqlite+aiosqlite:///{sqlite_file.as_posix()}"
    )
    with pytest.raises(ValueError):
        database_fixtures.resolve_database_target_url(
            {"name": "sqlite", "url": valid_url}, sqlite_file
        )
    with pytest.raises(ValueError):
        database_fixtures.resolve_database_target_url(
            {"name": "postgresql", "url": None}, sqlite_file
        )
    with pytest.raises(ValueError):
        database_fixtures.resolve_database_target_url(
            {"name": "postgresql", "url": ""}, sqlite_file
        )
    with pytest.raises(ValueError):
        database_fixtures.resolve_database_target_url(
            {"name": "postgresql", "url": "mysql+aiomysql://root@127.0.0.1:3306/db"},
            sqlite_file,
        )

    fake_sqlite_engine = SimpleNamespace(
        dialect=SimpleNamespace(name="sqlite"),
        url=SimpleNamespace(get_backend_name=lambda: "sqlite"),
    )
    with pytest.raises(AssertionError, match="实际引擎不匹配"):
        database_fixtures.assert_engine_matches_target(
            {"name": "postgresql", "url": valid_url}, fake_sqlite_engine
        )

    fake_ob_engine = SimpleNamespace(
        dialect=SimpleNamespace(name="mysql"),
        url=SimpleNamespace(get_backend_name=lambda: "oceanbase"),
    )
    database_fixtures.assert_engine_matches_target(
        {"name": "oceanbase", "url": "oceanbase+aiomysql://u:p@127.0.0.1:32881/native"},
        fake_ob_engine,
    )
    with pytest.raises(AssertionError, match="实际引擎不匹配"):
        database_fixtures.assert_engine_matches_target(
            {"name": "postgresql", "url": valid_url}, fake_ob_engine
        )

    # Redis 目标校验与离线 cache_settings 兼容。
    monkeypatch.delenv("DUSHAN_CACHE_TEST_REDIS", raising=False)
    assert cache_fixtures.load_redis_target() is None
    monkeypatch.setattr(cache_fixtures, "REDIS_TARGET", None)
    with pytest.raises(RuntimeError, match="真实 Redis"):
        cache_fixtures.redis_values()
    offline_settings = cache_fixtures.cache_settings(enabled=False)
    assert offline_settings.enabled is False

    for bad_redis in (
        "",
        "null",
        "{}",
        json.dumps({"host": "127.0.0.1", "port": 6379}),
        json.dumps({"host": "127.0.0.1", "port": 0, "clients": [{"name": "default", "db": 0}]}),
        json.dumps({"host": "127.0.0.1", "port": 6379, "clients": []}),
        json.dumps({"host": "127.0.0.1", "port": 6379, "clients": [{"name": "default", "db": 99}]}),
    ):
        monkeypatch.setenv("DUSHAN_CACHE_TEST_REDIS", bad_redis)
        with pytest.raises(ValueError):
            cache_fixtures.load_redis_target()


@pytest.mark.asyncio
async def test_fixture_defensive_contracts_preserve_explicit_falsy_and_reject_wrong_types(
    config_dir, module_package, tmp_path
):
    """核验夹具对省略与显式非法假值的区分，以及授权服务器协议字段快速失败。"""
    import base64
    import types
    from urllib.parse import urlencode

    pkg_name = "_dushan_test_starter_auth_pkg"
    pkg = types.ModuleType(pkg_name)
    pkg.__path__ = [str(DUSHAN_TEST_DIR / "framework/starter_auth")]
    sys.modules[pkg_name] = pkg
    try:
        support_spec = importlib.util.spec_from_file_location(
            f"{pkg_name}.support",
            DUSHAN_TEST_DIR / "framework/starter_auth/support.py",
        )
        assert support_spec is not None and support_spec.loader is not None
        auth_support_mod = importlib.util.module_from_spec(support_spec)
        sys.modules[support_spec.name] = auth_support_mod
        support_spec.loader.exec_module(auth_support_mod)

        server_spec = importlib.util.spec_from_file_location(
            f"{pkg_name}.local_authorization_server",
            DUSHAN_TEST_DIR / "framework/starter_auth/local_authorization_server.py",
        )
        assert server_spec is not None and server_spec.loader is not None
        local_auth_mod = importlib.util.module_from_spec(server_spec)
        sys.modules[server_spec.name] = local_auth_mod
        server_spec.loader.exec_module(local_auth_mod)
    finally:
        for mod_key in (
            f"{pkg_name}.local_authorization_server",
            f"{pkg_name}.support",
            pkg_name,
        ):
            sys.modules.pop(mod_key, None)

    LocalAuthorizationServer = local_auth_mod.LocalAuthorizationServer
    provider_case = auth_support_mod.provider_case

    root_conftest = _load_root_conftest()
    resolve_http_report_path = root_conftest.resolve_http_report_path

    # 1. conftest.py: DUSHAN_HTTP_REPORT 路径校验与 config_dir(base=...) 拒绝非映射。
    with pytest.raises(ValueError):
        resolve_http_report_path("", repo_root=tmp_path)
    with pytest.raises(ResourceOwnershipError):
        resolve_http_report_path(str(tmp_path / "outside.json"), repo_root=tmp_path)
    (tmp_path / "Temp").mkdir(exist_ok=True)
    with pytest.raises(ResourceOwnershipError):
        resolve_http_report_path(str(tmp_path / "Temp"), repo_root=tmp_path)
    report_dir = tmp_path / "Temp/existing-dir"
    report_dir.mkdir(parents=True)
    with pytest.raises(ValueError, match="不能指向目录"):
        resolve_http_report_path(str(report_dir), repo_root=tmp_path)
    valid_report = resolve_http_report_path(
        str(tmp_path / "Temp/out/http.json"), repo_root=tmp_path
    )
    assert valid_report.name == "http.json"

    with pytest.raises(TypeError, match="base 覆盖配置"):
        config_dir(base=[])
    with pytest.raises(TypeError, match="base 覆盖配置"):
        config_dir(base="")

    # 2. scanner_fixtures.py: 显式非映射 files 必须报 TypeError。
    with pytest.raises(TypeError, match="files 必须为映射"):
        module_package("bad_pkg", files=[])

    # 3. starter_auth/support.py: 显式非 AuthClientConfig 必须报 TypeError。
    with pytest.raises(TypeError, match="AuthClientConfig"):
        await provider_case("oidc", {}, config="")

    # 4. starter_auth/local_authorization_server.py:
    #    缺 code_verifier 报 400 invalid_grant；显式空串 nonce_override="" 保留；/revoke 缺 token 报 400。
    server = LocalAuthorizationServer()
    server.origin = "http://127.0.0.1:18080"
    server.nonce_override = ""
    async with asyncio.timeout(15):
        auth_query = urlencode(
            {
                "client_id": "client-a",
                "redirect_uri": "https://app.example.test/callback",
                "state": "state-1",
                "nonce": "orig-nonce",
                "scope": "openid profile",
                "code_challenge": "challenge-1",
                "code_challenge_method": "S256",
            }
        )
        status, _, extra = await server.dispatch("GET", f"/authorize?{auth_query}", b"", {})
        assert status == 302
        code = extra.split("code=")[1].split("&")[0].strip()

        status_missing, body_missing, _ = await server.dispatch(
            "POST",
            "/token",
            urlencode(
                {
                    "grant_type": "authorization_code",
                    "code": code,
                    "client_id": "client-a",
                    "client_secret": server.client_secret,
                    "redirect_uri": "https://app.example.test/callback",
                }
            ).encode(),
            {},
        )
        assert status_missing == 400
        assert body_missing["error"] == "invalid_grant"

        verifier = "valid-pkce-verifier-0123456789"
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .decode()
            .rstrip("=")
        )
        auth_query2 = urlencode(
            {
                "client_id": "client-a",
                "redirect_uri": "https://app.example.test/callback",
                "state": "state-2",
                "nonce": "orig-nonce",
                "scope": "openid profile",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        status2, _, extra2 = await server.dispatch("GET", f"/authorize?{auth_query2}", b"", {})
        assert status2 == 302
        code2 = extra2.split("code=")[1].split("&")[0].strip()

        token_status, token_body, _ = await server.dispatch(
            "POST",
            "/token",
            urlencode(
                {
                    "grant_type": "authorization_code",
                    "code": code2,
                    "code_verifier": verifier,
                    "client_id": "client-a",
                    "client_secret": server.client_secret,
                    "redirect_uri": "https://app.example.test/callback",
                }
            ).encode(),
            {},
        )
        assert token_status == 200
        id_token = token_body["id_token"]
        payload_b64 = id_token.split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
        assert claims["nonce"] == ""

        revoke_missing_status, revoke_missing_body, _ = await server.dispatch(
            "POST", "/revoke", b"", {}
        )
        assert revoke_missing_status == 400
        assert revoke_missing_body["error"] == "invalid_request"

        revoke_blank_status, revoke_blank_body, _ = await server.dispatch(
            "POST", "/revoke", urlencode({"token": "   "}).encode(), {}
        )
        assert revoke_blank_status == 400
        assert revoke_blank_body["error"] == "invalid_request"


@pytest.mark.skipif(os.name != "nt", reason="Windows 联接点与 PowerShell 路径校验")
def test_controlled_temp_rejects_junction_root_ancestor_and_equal_lane_tmp(tmp_path):
    """受控根或祖先为联接点时双端必须拒绝；工作副本配套 tmp 根本身双端均拒绝（AllowEqual=False）。"""

    def _mk_junction(link_path: Path, target_path: Path) -> None:
        res = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link_path), str(target_path)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert res.returncode == 0, res.stdout + res.stderr

    def _rm_junction(link_path: Path) -> None:
        if link_path.exists() or os.path.lexists(link_path):
            subprocess.run(
                ["cmd", "/c", "rmdir", str(link_path)],
                capture_output=True,
                text=True,
                timeout=15,
            )

    outside = tmp_path / "outside-secret"
    outside.mkdir()

    # 1. 受控根 <repo>\Temp 自身是指向仓外的联接点：直接传仓外目标路径或经 Temp 路径均须拒绝。
    repo_root_junc = tmp_path / "repo-root-junc"
    repo_root_junc.mkdir()
    temp_junc = repo_root_junc / "Temp"
    _mk_junction(temp_junc, outside)
    try:
        with pytest.raises(ResourceOwnershipError, match="符号链接或联接点"):
            ensure_within_controlled_temp(
                outside / "escape.json", repo_root=repo_root_junc, label="test_report"
            )
        with pytest.raises(ResourceOwnershipError, match="符号链接或联接点"):
            ensure_within_controlled_temp(
                temp_junc / "escape.json", repo_root=repo_root_junc, label="test_report"
            )
        with pytest.raises(ResourceOwnershipError, match="符号链接或联接点"):
            ensure_within_directory(outside / "escape.json", temp_junc, label="test_dir")
    finally:
        _rm_junction(temp_junc)

    # 2. 祖先目录为联接点时同样必须拒绝。
    real_parent = tmp_path / "real-parent"
    (real_parent / "repo/Temp/sub").mkdir(parents=True)
    ancestor_junc = tmp_path / "ancestor-junc"
    _mk_junction(ancestor_junc, real_parent)
    try:
        with pytest.raises(ResourceOwnershipError, match="符号链接或联接点"):
            ensure_within_controlled_temp(
                ancestor_junc / "repo/Temp/sub/file.json",
                repo_root=ancestor_junc / "repo",
                label="test_ancestor",
            )
    finally:
        _rm_junction(ancestor_junc)

    # 3. 受控根下的子目录联接点同样拒绝。
    repo_desc = tmp_path / "repo-desc"
    (repo_desc / "Temp").mkdir(parents=True)
    desc_junc = repo_desc / "Temp/escape-sub"
    _mk_junction(desc_junc, outside)
    try:
        with pytest.raises(ResourceOwnershipError, match="符号链接或联接点"):
            ensure_within_controlled_temp(
                desc_junc / "escape.json", repo_root=repo_desc, label="test_desc"
            )
    finally:
        _rm_junction(desc_junc)

    # 4. 工作副本配套 <lane>/tmp 根本身：Python 与 PowerShell 双端均拒绝，子路径均放行。
    lane_dir = tmp_path / "Temp/lane-parity/case1"
    work_dir = lane_dir / "work"
    lane_tmp = lane_dir / "tmp"
    lane_sub = lane_tmp / "tests"
    (work_dir / "Temp").mkdir(parents=True)
    lane_sub.mkdir(parents=True)

    with pytest.raises(ResourceOwnershipError, match="专用子路径"):
        ensure_within_controlled_temp(lane_tmp, repo_root=work_dir, label="lane_tmp_root")
    resolved_py = ensure_within_controlled_temp(
        lane_sub / "report.json", repo_root=work_dir, label="lane_tmp_sub"
    )
    assert resolved_py.name == "report.json"

    ps_probe = tmp_path / "probe_controlled_temp.ps1"
    ps_probe.write_text(
        "param([string]$InputTempRoot, [string]$RepoRoot)\n"
        "$ErrorActionPreference = 'Stop'\n"
        f". {_ps_quote(str(TEST_RESOURCES_DIR / 'resource-common.ps1'))}\n"
        "$r = Resolve-ControlledTempRoot -InputTempRoot $InputTempRoot -WasBound $true -RepoRoot $RepoRoot -DefaultLeaf 'tests'\n"
        "Write-Output $r\n",
        encoding="utf-8",
    )
    ps_env = dict(os.environ, TEMP=str(tmp_path), TMP=str(tmp_path), TMPDIR=str(tmp_path))

    ps_equal = _run_ps1(
        ps_probe,
        ["-InputTempRoot", str(lane_tmp), "-RepoRoot", str(work_dir)],
        ps_env,
        work_dir,
    )
    assert ps_equal.returncode != 0
    assert "EQUAL_TO_ANCHOR" in (ps_equal.stderr + ps_equal.stdout)

    ps_sub = _run_ps1(
        ps_probe,
        ["-InputTempRoot", str(lane_sub), "-RepoRoot", str(work_dir)],
        ps_env,
        work_dir,
    )
    assert ps_sub.returncode == 0, ps_sub.stdout + ps_sub.stderr
    assert Path(ps_sub.stdout.strip()).parent.resolve() == lane_sub.resolve()

    # PowerShell 侧同样拒绝受控根本身为联接点。
    ps_junc_repo = tmp_path / "ps-junc-repo"
    ps_junc_repo.mkdir()
    ps_temp_junc = ps_junc_repo / "Temp"
    _mk_junction(ps_temp_junc, outside)
    try:
        ps_junc_res = _run_ps1(
            ps_probe,
            ["-InputTempRoot", str(ps_temp_junc / "sub"), "-RepoRoot", str(ps_junc_repo)],
            ps_env,
            ps_junc_repo,
        )
        assert ps_junc_res.returncode != 0
        assert "REPARSE_PATH" in (ps_junc_res.stderr + ps_junc_res.stdout)
    finally:
        _rm_junction(ps_temp_junc)


@pytest.mark.skipif(os.name != "nt", reason="资源脚本面向 Windows PowerShell")
def test_readiness_loops_fail_fast_on_start_error_and_respect_inspect_deadline(tmp_path):
    """探测命令非超时启动失败必须立即抛出不空转；Get-OwnedState 挂起受总超时约束。"""
    fake_repo = _create_fake_repo(tmp_path)
    test_res_script = fake_repo / "dushan-test/tools/test-resources/test-resources.ps1"
    multidb_script = fake_repo / "dushan-test/tools/test-resources/multidb-resources.ps1"

    bin_dir = tmp_path / "fastfail-bins"
    wsl_bin = tmp_path / "fastfail-wsl"
    compile_dir = tmp_path / "fastfail-compile"
    state_dir = tmp_path / "fastfail-state"
    for d in (bin_dir, wsl_bin, compile_dir, state_dir):
        d.mkdir(parents=True)

    mysqld_cs = r"""
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;

public static class Program {
    public static int Main(string[] args) {
        bool initOnly = false;
        string datadir = "", pidFile = "";
        int port = 0;
        foreach (string arg in args) {
            if (arg == "--initialize-insecure") initOnly = true;
            else if (arg.StartsWith("--datadir=")) datadir = arg.Substring("--datadir=".Length);
            else if (arg.StartsWith("--pid-file=")) pidFile = arg.Substring("--pid-file=".Length);
            else if (arg.StartsWith("--port=")) port = int.Parse(arg.Substring("--port=".Length));
        }
        if (initOnly) {
            Directory.CreateDirectory(datadir);
            File.WriteAllText(Path.Combine(datadir, "mysql.ibd"), "ok");
            File.WriteAllText(Path.Combine(datadir, "uuid.txt"), Guid.NewGuid().ToString());
            return 0;
        }
        string uuid = File.ReadAllText(Path.Combine(datadir, "uuid.txt")).Trim();
        Directory.CreateDirectory(Path.GetDirectoryName(pidFile));
        File.WriteAllText(pidFile, System.Diagnostics.Process.GetCurrentProcess().Id.ToString());
        TcpListener listener = new TcpListener(IPAddress.Loopback, port);
        listener.Start();
        bool running = true;
        while (running) {
            using (TcpClient client = listener.AcceptTcpClient())
            using (NetworkStream stream = client.GetStream())
            using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
            using (StreamWriter writer = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush = true }) {
                string cmd = reader.ReadLine();
                if (cmd == "PING") writer.WriteLine("ALIVE");
                else if (cmd == "VARIABLES") {
                    writer.WriteLine("| datadir | " + datadir + "\\ |");
                    writer.WriteLine("| port | " + port + " |");
                    writer.WriteLine("| server_uuid | " + uuid + " |");
                    writer.WriteLine("| pid_file | " + pidFile + " |");
                    writer.WriteLine("END");
                } else if (cmd == "SELECT @@datadir, @@port, @@server_uuid, @@pid_file;") {
                    writer.WriteLine(datadir + "\\\t" + port + "\t" + uuid + "\t" + pidFile);
                    if (reader.ReadLine() == "SHUTDOWN;") {
                        writer.WriteLine("OK");
                        running = false;
                    }
                }
            }
        }
        listener.Stop();
        return 0;
    }
}
"""
    mysqladmin_cs = r"""
using System;
using System.IO;
using System.Net.Sockets;
using System.Text;

public static class Program {
    public static int Main(string[] args) {
        int port = 0;
        string cmd = "";
        for (int i = 0; i < args.Length; i++) {
            if (args[i] == "-P" && i + 1 < args.Length) port = int.Parse(args[++i]);
            else if (args[i] == "ping" || args[i] == "variables") cmd = args[i];
        }
        try {
            using (TcpClient client = new TcpClient("127.0.0.1", port))
            using (NetworkStream stream = client.GetStream())
            using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
            using (StreamWriter writer = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush = true }) {
                if (Array.IndexOf(args, "--unbuffered") >= 0) {
                    if (Array.IndexOf(args, "--skip-reconnect") < 0) return 2;
                    writer.WriteLine(Console.ReadLine());
                    Console.WriteLine(reader.ReadLine());
                    Console.Out.Flush();
                    if (Console.ReadLine() != "SHUTDOWN;") return 2;
                    writer.WriteLine("SHUTDOWN;");
                    return reader.ReadLine() == "OK" ? 0 : 1;
                }
                writer.WriteLine(cmd.ToUpperInvariant());
                if (cmd == "ping") return reader.ReadLine() == "ALIVE" ? 0 : 1;
                if (cmd == "variables") {
                    string line;
                    while ((line = reader.ReadLine()) != null && line != "END") Console.WriteLine(line);
                    return 0;
                }
            }
        } catch { return 1; }
        return 1;
    }
}
"""
    redis_server_cs = r"""
using System;
using System.Threading;

public static class Program {
    public static int Main(string[] args) {
        Thread.Sleep(60000);
        return 0;
    }
}
"""
    wsl_inspect_hang_cs = r"""
using System;
using System.IO;
using System.Threading;

public static class Program {
    public static int Main(string[] args) {
        string stateDir = Environment.GetEnvironmentVariable("STUB_DOCKER_STATE_DIR");
        Directory.CreateDirectory(stateDir);
        int idx = 0;
        while (idx < args.Length && args[idx] != "systemctl" && args[idx] != "docker") idx++;
        if (idx >= args.Length) return 1;
        if (args[idx] == "systemctl") { Console.WriteLine("active"); return 0; }
        idx++;
        if (idx + 1 < args.Length && args[idx] == "--config") idx += 2;
        string sub = args[idx++];
        if (sub == "inspect") {
            if (Environment.GetEnvironmentVariable("STUB_INSPECT_HANG") == "1") {
                Thread.Sleep(60000);
                return 1;
            }
            string reference = args[args.Length - 1];
            foreach (string file in Directory.GetFiles(stateDir, "*.container")) {
                string line = File.ReadAllText(file).Trim();
                string[] parts = line.Split('|');
                if (parts.Length >= 2 && (parts[0] == reference || parts[1].TrimStart('/') == reference)) {
                    Console.WriteLine(line);
                    return 0;
                }
            }
            Console.Error.WriteLine("No such object: " + reference);
            return 1;
        }
        if (sub == "run") {
            string name = "", managed = "", scopeId = "", root = "", runId = "", db = "";
            for (int i = idx; i < args.Length; i++) {
                if (args[i] == "--name" && i + 1 < args.Length) name = args[++i];
                else if (args[i] == "--label" && i + 1 < args.Length) {
                    string kv = args[++i];
                    int eq = kv.IndexOf('=');
                    string k = kv.Substring(0, eq), v = kv.Substring(eq + 1);
                    if (k == "dushan.managed") managed = v;
                    else if (k == "dushan.scope_id") scopeId = v;
                    else if (k == "dushan.resource_root") root = v;
                    else if (k == "dushan.run_id") runId = v;
                    else if (k == "dushan.database") db = v;
                }
            }
            string cid = Guid.NewGuid().ToString("N") + Guid.NewGuid().ToString("N");
            File.WriteAllText(
                Path.Combine(stateDir, cid + ".container"),
                string.Join("|", new[] { cid, "/" + name, "running", managed, scopeId, root, runId, db })
            );
            Console.WriteLine(cid);
            return 0;
        }
        if (sub == "rm") {
            string target = args[args.Length - 1];
            foreach (string file in Directory.GetFiles(stateDir, "*.container")) {
                string[] parts = File.ReadAllText(file).Trim().Split('|');
                if (parts.Length >= 2 && (parts[0] == target || parts[1].TrimStart('/') == target)) {
                    File.Delete(file);
                    break;
                }
            }
            return 0;
        }
        return 0;
    }
}
"""
    _compile_csharp_exe(mysqld_cs, bin_dir / "mysqld.exe", compile_dir)
    _compile_csharp_exe(mysqladmin_cs, bin_dir / "mysqladmin.exe", compile_dir)
    shutil.copy2(bin_dir / "mysqladmin.exe", bin_dir / "mysql.exe")
    _compile_csharp_exe(redis_server_cs, bin_dir / "redis-server.exe", compile_dir)
    _compile_csharp_exe(wsl_inspect_hang_cs, wsl_bin / "wsl.exe", compile_dir)
    # 故意放入不可执行的假 redis-cli.exe，验证 Wait-RedisReady 立即抛启动错而非空转至 60s。
    (bin_dir / "redis-cli.exe").write_text("not a valid win32 executable", encoding="utf-8")

    base_env = dict(os.environ, TEMP=str(tmp_path), TMP=str(tmp_path), TMPDIR=str(tmp_path))
    m_port = _find_free_port()
    r_port = _find_free_port({m_port})
    bad_cli_root = fake_repo / "Temp/bad-redis-cli"
    t0 = time.monotonic()
    bad_cli_res = _run_ps1(
        test_res_script,
        [
            "-Action",
            "start",
            "-ResourceRoot",
            str(bad_cli_root),
            "-MysqlBin",
            str(bin_dir),
            "-RedisServer",
            str(bin_dir),
            "-MysqlPort",
            str(m_port),
            "-RedisPort",
            str(r_port),
            "-StartupTimeoutSeconds",
            "60",
        ],
        base_env,
        fake_repo,
        timeout=30,
    )
    elapsed_cli = time.monotonic() - t0
    assert bad_cli_res.returncode != 0
    assert elapsed_cli < 15.0, f"非超时启动失败被吞并并空转：{elapsed_cli:.1f}s"
    assert "DEADLINE_EXCEEDED" not in (bad_cli_res.stderr + bad_cli_res.stdout)
    assert not (bad_cli_root / "resources.json").exists()
    assert _is_port_free(m_port) and _is_port_free(r_port)

    # 2. multidb-resources.ps1：TiDB 探针客户端为不可执行文件时立即失败并回滚容器，不空转 60s。
    bad_mysql_exe = tmp_path / "corrupt-mysql.exe"
    bad_mysql_exe.write_text("not a valid win32 executable", encoding="utf-8")
    multidb_env = dict(
        base_env,
        PATH=str(wsl_bin) + os.pathsep + os.environ["PATH"],
        STUB_DOCKER_STATE_DIR=str(state_dir),
    )
    tidb_root = fake_repo / "Temp/tidb-bad-client"
    assert _is_port_free(34000)
    tidb_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tidb_sock.bind(("127.0.0.1", 34000))
    tidb_sock.listen(5)
    # 先不占用 34000（否则启动前端口检查会直接拒启），改为后台线程在 .container 出现后立即绑定 34000。
    tidb_sock.close()
    stop_tidb_port = threading.Event()
    tidb_bound: list[socket.socket] = []
    tidb_watcher_err: list[BaseException] = []

    def bind_tidb_when_started():
        try:
            while not stop_tidb_port.is_set():
                if list(state_dir.glob("*.container")) and not tidb_bound:
                    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    sock.bind(("127.0.0.1", 34000))
                    sock.listen(5)
                    tidb_bound.append(sock)
                time.sleep(0.02)
        except Exception as exc:
            tidb_watcher_err.append(exc)

    tidb_thread = threading.Thread(target=bind_tidb_when_started, daemon=True)
    tidb_thread.start()
    try:
        t1 = time.monotonic()
        tidb_bad_res = _run_ps1(
            multidb_script,
            [
                "-Action",
                "start",
                "-Databases",
                "tidb",
                "-ResourceRoot",
                str(tidb_root),
                "-MysqlBin",
                str(bad_mysql_exe),
                "-StartupTimeoutSeconds",
                "60",
            ],
            multidb_env,
            fake_repo,
            timeout=30,
        )
        elapsed_tidb = time.monotonic() - t1
    finally:
        stop_tidb_port.set()
        tidb_thread.join(timeout=5)
        for sock in tidb_bound:
            sock.close()
    assert not tidb_thread.is_alive()
    assert tidb_watcher_err == []
    assert tidb_bad_res.returncode != 0
    assert elapsed_tidb < 15.0, f"TiDB 非超时启动失败被吞并并空转：{elapsed_tidb:.1f}s"
    assert "DEADLINE_EXCEEDED" not in (tidb_bad_res.stderr + tidb_bad_res.stdout)
    assert list(state_dir.glob("*.container")) == []
    assert not (tidb_root / "resources.json").exists()

    # 3. Get-OwnedState 中 docker inspect 挂起时同样受 -StartupTimeoutSeconds 总时限约束（3s 内收口）。
    inspect_root = fake_repo / "Temp/inspect-hang"
    t2 = time.monotonic()
    inspect_hang_res = _run_ps1(
        multidb_script,
        [
            "-Action",
            "start",
            "-Databases",
            "postgresql",
            "-ResourceRoot",
            str(inspect_root),
            "-StartupTimeoutSeconds",
            "3",
        ],
        dict(multidb_env, STUB_INSPECT_HANG="1"),
        fake_repo,
        timeout=25,
    )
    elapsed_inspect = time.monotonic() - t2
    assert inspect_hang_res.returncode != 0
    assert elapsed_inspect < 12.0, f"Get-OwnedState 未受总时限约束，耗时 {elapsed_inspect:.1f}s"
    assert not (inspect_root / "resources.json").exists()


@pytest.mark.parametrize("entry", ["schema", "seeds"])
@pytest.mark.parametrize(
    "case", ["owned", "missing", "duplicate", "view", "foreign", "multiple_rows", "extra"]
)
def test_mysql_counts_exclude_only_the_current_run_marker(monkeypatch, tmp_path, entry, case):
    from contextlib import nullcontext
    from unittest.mock import MagicMock

    from fixtures import resource_ownership

    path = (
        "framework/starter_database/test_mysql_schema_export.py"
        if entry == "schema"
        else "server/unit/test_sql_dialect_seeds.py"
    )
    spec = importlib.util.spec_from_file_location(entry, DUSHAN_TEST_DIR / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    manifest = _make_manifest(tmp_path / "Temp/mysql", 39601, 39602, [0])
    resources = json.loads(manifest.read_bytes())
    monkeypatch.setattr(resource_ownership, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("DUSHAN_SYSTEM_RESOURCES", str(manifest))
    connection = MagicMock()
    name = "isolated"
    monkeypatch.setattr(
        module, "owned_mysql_database", lambda **kw: nullcontext((resources, name, connection))
    )
    tables = [
        (f"{prefix}_{i}", "BASE TABLE")
        for prefix, count in (("system", 33), ("infra", 18), ("member", 15), ("crm", 4), ("im", 3))
        for i in range(count)
    ]
    if case != "missing":
        tables.append(("dushan_test_owner", "VIEW" if case == "view" else "BASE TABLE"))
    if case == "duplicate":
        tables.append(("dushan_test_owner", "BASE TABLE"))
    if case == "extra":
        tables.append(("dushan_test_owner_old", "BASE TABLE"))

    cursor = connection.cursor.return_value.__enter__.return_value
    stamp = hashlib.sha256(f"{resources['run_id']}:{name}".encode()).hexdigest()

    def execute(sql, *args):
        if "information_schema.tables" in sql.lower():
            rows = tables
            if "TABLE_TYPE='BASE TABLE'" in sql.upper():
                rows = [row for row in rows if row[1] == "BASE TABLE"]
            if "TABLE_TYPE" not in sql.upper().split("FROM")[0]:
                rows = [(table,) for table, _ in rows]
            cursor.fetchall.return_value = rows
        elif sql.startswith("SELECT @@datadir"):
            cursor.fetchone.side_effect = [
                (
                    resources["mysql_datadir"],
                    resources["mysql_port"],
                    resources["mysql_server_uuid"],
                    resources["mysql_pid_file"],
                    resources["run_id"],
                ),
                None,
            ]
        elif sql.startswith("SELECT owner_id"):
            marker = ("other" if case == "foreign" else stamp, name)
            cursor.fetchone.side_effect = [marker, marker if case == "multiple_rows" else None]
        elif sql.startswith(("SELECT COUNT(*) FROM member_config", "SELECT column_name,")):
            raise LookupError("已进入后续业务校验")
        else:
            pytest.fail("出现意外的数据库操作")

    cursor.execute.side_effect = execute
    if case == "owned":
        expected = pytest.raises(LookupError, match="已进入后续业务校验")
    elif case in {"foreign", "multiple_rows"}:
        expected = pytest.raises(ResourceOwnershipError, match="MySQL 库运行标记不匹配")
    else:
        expected = pytest.raises(AssertionError)
    with expected:
        if entry == "schema":
            module.test_generated_mysql_schema_and_all_seeds()
        else:
            module.TestSqlDialectSeeds.test_real_mysql_empty_load_bootstrap_once_and_builtin_client_roundtrip(
                tmp_path
            )

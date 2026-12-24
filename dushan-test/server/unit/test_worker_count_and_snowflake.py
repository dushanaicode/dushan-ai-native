import subprocess
from unittest.mock import Mock

import pytest

import server.launcher.server_launcher as entry
from fixtures.config_factory import ConfigFactory
from framework.starter_config.provider.bootstrap_config_error import BootstrapConfigError
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.id.snowflake_utils import SNOWFLAKE_EPOCH_MS, SnowflakeUtils
from framework.starter_database.session.session_provider import SessionProvider
from server.bootstrap.bootstrap_error import BootstrapError
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.config.application_settings import ApplicationSettings
from server.starter_server import StarterServer


def _sqlite_database_config(tmp_path, *, name="db.sqlite", id_strategy="snowflake", machine_id=11):
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(
        enabled=True,
        health_check_enabled=False,
        slow_query_enabled=False,
        id_strategy=id_strategy,
        snowflake_machine_id=machine_id,
    )
    values["connect_timeout_seconds"] = 2
    values["pool"].update(size=4, max_overflow=0, timeout_seconds=2)
    values["sources"] = [
        {
            "name": "primary",
            "url": f"sqlite+aiosqlite:///{(tmp_path / name).as_posix()}",
            "role": "primary",
            "weight": 100,
            "pool": None,
            "tls": None,
        }
    ]
    return values


def _minimal_database_steps():
    return tuple(
        step
        for step in APP_BOOTSTRAP_STEPS
        if step.name in {"配置绑定", "Loguru 日志", "模块定义与国际化", "数据库资源"}
    )


@pytest.mark.parametrize("engine", ["granian", "uvicorn"])
@pytest.mark.parametrize("source", ["yaml", "env"])
def test_launcher_rejects_multi_worker_snowflake_before_spawning_child(
    config_dir, tmp_path, monkeypatch, capsys, engine, source
):
    env_key = f"{engine.upper()}_WORKERS"
    monkeypatch.delenv("GRANIAN_WORKERS", raising=False)
    monkeypatch.delenv("UVICORN_WORKERS", raising=False)
    monkeypatch.delenv("DUSHAN_SERVER_WORKERS", raising=False)
    config = {
        "banner": {"enabled": False},
        "server": {"engine": engine, "reload": False},
        engine: {"workers": 2 if source == "yaml" else 1},
        "config": {
            "models": {"database": _sqlite_database_config(tmp_path, machine_id=41)},
        },
    }
    if source == "env":
        monkeypatch.setenv(env_key, "2")
    root = config_dir(config)
    spawn = Mock(side_effect=AssertionError("非法多进程雪花配置不应启动子进程"))
    monkeypatch.setattr(entry.subprocess, "run", spawn)

    exit_code = entry.ServerLauncher.run(
        ["--server", engine, "--env", "test", "--config-dir", str(root)]
    )
    assert exit_code == 2
    assert spawn.call_count == 0
    assert "snowflake" in capsys.readouterr().err


@pytest.mark.parametrize("engine", ["granian", "uvicorn"])
async def test_launcher_reload_normalizes_workers_to_one_and_allows_snowflake(
    config_dir, tmp_path, monkeypatch, engine
):
    monkeypatch.delenv("GRANIAN_WORKERS", raising=False)
    monkeypatch.delenv("UVICORN_WORKERS", raising=False)
    monkeypatch.delenv("DUSHAN_SERVER_WORKERS", raising=False)
    monkeypatch.setenv(f"{engine.upper()}_WORKERS", "3")
    root = config_dir(
        {
            "banner": {"enabled": False},
            "server": {"engine": engine, "reload": True},
            engine: {"workers": 3},
            "config": {
                "models": {"database": _sqlite_database_config(tmp_path, machine_id=42)},
            },
        }
    )
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(entry.subprocess, "run", fake_run)
    assert (
        entry.ServerLauncher.run(["--server", engine, "--env", "test", "--config-dir", str(root)])
        == 0
    )
    command, kwargs = calls[0]
    assert command[command.index("--workers") + 1] == "1"
    assert "--reload" in command
    child_env = kwargs["env"]
    assert child_env["DUSHAN_SERVER_WORKERS"] == "1"
    assert not any(key.startswith(("UVICORN_", "GRANIAN_")) for key in child_env)

    app = StarterServer.create_app(environ=child_env, steps=_minimal_database_steps())
    parsed = app.state.bootstrap.bootstrap_config.get_config(ApplicationSettings)
    assert getattr(parsed, engine).workers == 1
    async with app.router.lifespan_context(app):
        generated = app.state.database.next_id()
        assert SnowflakeUtils.parse_id(generated)["machine_id"] == 42


@pytest.mark.parametrize("engine", ["granian", "uvicorn"])
async def test_launcher_env_override_propagates_effective_workers_in_both_directions(
    config_dir, tmp_path, monkeypatch, engine
):
    env_key = f"{engine.upper()}_WORKERS"
    monkeypatch.delenv("GRANIAN_WORKERS", raising=False)
    monkeypatch.delenv("UVICORN_WORKERS", raising=False)
    monkeypatch.delenv("DUSHAN_SERVER_WORKERS", raising=False)

    # 反向覆盖：YAML 配 3，环境覆盖为 1；子进程读取到 1，不再误拒单进程雪花。
    root_down = config_dir(
        {
            "banner": {"enabled": False},
            "server": {"engine": engine, "reload": False},
            engine: {"workers": 3},
            "config": {
                "models": {
                    "database": _sqlite_database_config(tmp_path, name="down.sqlite", machine_id=43)
                },
            },
        }
    )
    monkeypatch.setenv(env_key, "1")
    captured = []
    monkeypatch.setattr(
        entry.subprocess,
        "run",
        lambda command, **kwargs: (
            captured.append((command, kwargs)),
            subprocess.CompletedProcess(command, 0),
        )[1],
    )
    assert (
        entry.ServerLauncher.run(
            ["--server", engine, "--env", "test", "--config-dir", str(root_down)]
        )
        == 0
    )
    command, kwargs = captured[-1]
    assert command[command.index("--workers") + 1] == "1"
    assert kwargs["env"]["DUSHAN_SERVER_WORKERS"] == "1"
    app_down = StarterServer.create_app(environ=kwargs["env"], steps=_minimal_database_steps())
    assert (
        getattr(
            app_down.state.bootstrap.bootstrap_config.get_config(ApplicationSettings), engine
        ).workers
        == 1
    )
    async with app_down.router.lifespan_context(app_down):
        assert SnowflakeUtils.parse_id(app_down.state.database.next_id())["machine_id"] == 43

    # 正向覆盖：YAML 配 1，环境覆盖为 3（数据库关闭时父进程允许启动）；子进程必须看到 3。
    root_up = config_dir(
        {
            "banner": {"enabled": False},
            "server": {"engine": engine, "reload": False},
            engine: {"workers": 1},
        }
    )
    monkeypatch.setenv(env_key, "3")
    assert (
        entry.ServerLauncher.run(
            ["--server", engine, "--env", "test", "--config-dir", str(root_up)]
        )
        == 0
    )
    command, kwargs = captured[-1]
    assert command[command.index("--workers") + 1] == "3"
    assert kwargs["env"]["DUSHAN_SERVER_WORKERS"] == "3"
    app_up = StarterServer.create_app(environ=kwargs["env"], steps=_minimal_database_steps())
    assert (
        getattr(
            app_up.state.bootstrap.bootstrap_config.get_config(ApplicationSettings), engine
        ).workers
        == 3
    )


@pytest.mark.parametrize("engine", ["granian", "uvicorn"])
async def test_direct_asgi_app_rejects_multi_worker_snowflake_and_allows_database_strategy(
    config_dir, tmp_path, engine
):
    bad_root = config_dir(
        {
            "banner": {"enabled": False},
            "server": {"engine": engine, "reload": False},
            engine: {"workers": 2},
            "config": {
                "models": {
                    "database": _sqlite_database_config(tmp_path, name="bad.sqlite", machine_id=44)
                },
            },
        }
    )
    bad_app = StarterServer.create_app(
        base_dir=bad_root, environ={}, steps=_minimal_database_steps()
    )
    with pytest.raises(BootstrapError) as failure:
        async with bad_app.router.lifespan_context(bad_app):
            pytest.fail("多进程雪花应用不应启动成功")
    assert isinstance(failure.value.__cause__, BootstrapConfigError)
    assert bad_app.state.database is None

    ok_root = config_dir(
        {
            "banner": {"enabled": False},
            "server": {"engine": engine, "reload": False},
            engine: {"workers": 2},
            "config": {
                "models": {
                    "database": _sqlite_database_config(
                        tmp_path, name="ok.sqlite", id_strategy="database", machine_id=None
                    )
                },
            },
        }
    )
    ok_app = StarterServer.create_app(base_dir=ok_root, environ={}, steps=_minimal_database_steps())
    async with ok_app.router.lifespan_context(ok_app):
        assert ok_app.state.database is not None and ok_app.state.database.is_ready


@pytest.mark.parametrize("raw_workers", ["", "0", "-1", "abc", "1.5", " 1 "])
def test_invalid_runtime_workers_env_fails_fast(config_dir, raw_workers):
    root = config_dir({"banner": {"enabled": False}, "server": {"reload": False}})
    with pytest.raises(BootstrapConfigError):
        StarterServer.create_app(base_dir=root, environ={"DUSHAN_SERVER_WORKERS": raw_workers})


def test_conflicting_runtime_workers_env_fails_fast(config_dir, monkeypatch):
    root = config_dir(
        {"banner": {"enabled": False}, "server": {"engine": "uvicorn", "reload": False}}
    )
    with pytest.raises(BootstrapConfigError):
        StarterServer.create_app(
            base_dir=root,
            environ={"UVICORN_WORKERS": "2", "DUSHAN_SERVER_WORKERS": "1"},
        )
    reload_root = config_dir(
        {"banner": {"enabled": False}, "server": {"engine": "uvicorn", "reload": True}}
    )
    with pytest.raises(BootstrapConfigError):
        StarterServer.create_app(base_dir=reload_root, environ={"DUSHAN_SERVER_WORKERS": "2"})

    monkeypatch.delenv("UVICORN_WORKERS", raising=False)
    monkeypatch.setenv("DUSHAN_SERVER_WORKERS", "2")
    spawn = Mock(side_effect=AssertionError("矛盾的运行时并发数不应启动子进程"))
    monkeypatch.setattr(entry.subprocess, "run", spawn)
    assert (
        entry.ServerLauncher.run(
            ["--server", "uvicorn", "--env", "test", "--config-dir", str(root)]
        )
        == 2
    )
    assert spawn.call_count == 0


async def test_duplicate_snowflake_machine_id_rejected_and_distinct_instances_split_same_millisecond(
    tmp_path, monkeypatch
):
    settings_a = DatabaseSettings.model_validate(
        _sqlite_database_config(tmp_path, name="inst_a.sqlite", machine_id=51)
    )
    settings_dup = DatabaseSettings.model_validate(
        _sqlite_database_config(tmp_path, name="inst_dup.sqlite", machine_id=51)
    )
    settings_b = DatabaseSettings.model_validate(
        _sqlite_database_config(tmp_path, name="inst_b.sqlite", machine_id=52)
    )

    first = SessionProvider(settings_a)
    duplicate = SessionProvider(settings_dup)
    second = SessionProvider(settings_b)

    async with first.lifespan():
        with pytest.raises(ValueError, match="机器号"):
            await duplicate.open()
        assert not duplicate.is_ready

        async with second.lifespan():
            fixed_ms = SNOWFLAKE_EPOCH_MS + 5000
            monkeypatch.setattr(
                first._transactions.policy.ids, "_current_timestamp_ms", lambda: fixed_ms
            )
            monkeypatch.setattr(
                second._transactions.policy.ids, "_current_timestamp_ms", lambda: fixed_ms
            )
            ids_a = [first.next_id() for _ in range(8)]
            ids_b = [second.next_id() for _ in range(8)]
            assert len(set(ids_a) | set(ids_b)) == 16
            assert all(SnowflakeUtils.parse_id(item)["machine_id"] == 51 for item in ids_a)
            assert all(SnowflakeUtils.parse_id(item)["machine_id"] == 52 for item in ids_b)
            assert all(
                SnowflakeUtils.parse_id(item)["timestamp_ms"] == fixed_ms for item in ids_a + ids_b
            )

    # 第一个实例关闭释放机器号后，新实例可以重新使用该机器号。
    async with duplicate.lifespan():
        assert SnowflakeUtils.parse_id(duplicate.next_id())["machine_id"] == 51


async def test_failed_session_provider_open_releases_claimed_machine_id(tmp_path, monkeypatch):
    settings = DatabaseSettings.model_validate(
        _sqlite_database_config(tmp_path, name="fail_open.sqlite", machine_id=53)
    )
    failing = SessionProvider(settings)

    async def fail_registry_open():
        raise RuntimeError("connect failed")

    monkeypatch.setattr(failing._registry, "open", fail_registry_open)
    with pytest.raises(RuntimeError, match="connect failed"):
        await failing.open()

    recovery = SessionProvider(settings)
    async with recovery.lifespan():
        assert SnowflakeUtils.parse_id(recovery.next_id())["machine_id"] == 53


def test_worker_count_guard_rejects_boolean_and_launcher_redacts_invalid_database_url(
    config_dir, monkeypatch, capsys
):
    from server.launcher.worker_count_guard import WorkerCountGuard

    with pytest.raises(ValueError, match="大于零"):
        WorkerCountGuard.resolve(True, False)

    monkeypatch.delenv("GRANIAN_WORKERS", raising=False)
    monkeypatch.delenv("UVICORN_WORKERS", raising=False)
    monkeypatch.delenv("DUSHAN_SERVER_WORKERS", raising=False)
    monkeypatch.setenv("DATABASE_ENABLED", "true")
    monkeypatch.setenv(
        "DATABASE_SOURCES",
        '[{"name":"primary","url":"mysql+aiomysql://root:never-leak-pass@localhost/test","role":"primary","weight":0,"pool":null,"tls":null}]',
    )
    root = config_dir({"banner": {"enabled": False}})
    spawn = Mock(side_effect=AssertionError("非法数据库配置不应启动子进程"))
    monkeypatch.setattr(entry.subprocess, "run", spawn)
    assert (
        entry.ServerLauncher.run(
            ["--server", "uvicorn", "--env", "test", "--config-dir", str(root)]
        )
        == 2
    )
    assert spawn.call_count == 0
    assert "never-leak-pass" not in capsys.readouterr().err


@pytest.mark.parametrize("engine", ["granian", "uvicorn"])
async def test_child_websocket_local_transport_uses_launcher_effective_workers(
    config_dir, module_package, monkeypatch, engine
):
    from framework.starter_websocket.definitions.constants.websocket_error_codes import (
        WebSocketErrorCodes,
    )
    from framework.starter_websocket.exception.websocket_exception import WebSocketException

    source = """
from framework.starter_di.decorators.components import service
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_security.spi.permission_provider import PermissionProvider
from framework.starter_security.spi.token_provider import TokenProvider
from framework.starter_web.routing.route_policy import RoutePolicy
from framework.starter_websocket.decorators.socket_audience import socket_audience
from framework.starter_websocket.model.audience_definition import AudienceDefinition
from framework.starter_websocket.spi.websocket_ticket_provider import WebSocketTicketProvider


@socket_audience(
    AudienceDefinition(
        key="worker-check",
        policy=RoutePolicy(realm=SecurityRealm.ACCOUNT),
        send_policy=RoutePolicy(realm=SecurityRealm.ACCOUNT),
        workload_capability=None,
        allow_global_targets=False,
    )
)
class WorkerCheckAudience:
    pass


@service(interface=TokenProvider)
class DummyTokens(TokenProvider):
    async def resolve(self, digest, *, application_id, domain):
        return None


@service(interface=PermissionProvider)
class DummyPermissions(PermissionProvider):
    async def snapshot(self, identity, *, binding):
        return None


@service(interface=WebSocketTicketProvider)
class DummyTickets(WebSocketTicketProvider):
    async def consume(self, ticket, *, application_id, domain, audience):
        return None
"""
    module_package(f"ws_worker_check_{engine}", scan_roots=(".",), files={"components.py": source})
    env_key = f"{engine.upper()}_WORKERS"
    monkeypatch.delenv("GRANIAN_WORKERS", raising=False)
    monkeypatch.delenv("UVICORN_WORKERS", raising=False)
    monkeypatch.delenv("DUSHAN_SERVER_WORKERS", raising=False)
    ws_steps = tuple(
        step
        for step in APP_BOOTSTRAP_STEPS
        if step.name
        in {
            "配置绑定",
            "Loguru 日志",
            "模块定义与国际化",
            "追踪资源",
            "本站安全资源",
            "WebSocket 实时连接",
            "Web 路由",
        }
    )

    def make_config(yaml_workers: int):
        return {
            "banner": {"enabled": False},
            "server": {"engine": engine, "reload": False},
            engine: {"workers": yaml_workers},
            "modules": {
                "packages": ["framework", f"ws_worker_check_{engine}"],
                "enabled": ["framework", f"ws_worker_check_{engine}"],
            },
            "config": {
                "models": {
                    "security": {"enabled": True},
                    "websocket": {
                        "enabled": True,
                        "transport": "local",
                        "allowed_origins": ["https://test.example"],
                    },
                }
            },
        }

    captured = []
    monkeypatch.setattr(
        entry.subprocess,
        "run",
        lambda command, **kwargs: (
            captured.append((command, kwargs)),
            subprocess.CompletedProcess(command, 0),
        )[1],
    )

    # 正向覆盖：YAML=1，环境=3；子进程 WebSocketStep 必须看到 3 并拒绝本地单进程传输。
    root_multi = config_dir(make_config(1))
    monkeypatch.setenv(env_key, "3")
    assert (
        entry.ServerLauncher.run(
            ["--server", engine, "--env", "test", "--config-dir", str(root_multi)]
        )
        == 0
    )
    app_multi = StarterServer.create_app(environ=captured[-1][1]["env"], steps=ws_steps)
    with pytest.raises(BootstrapError) as failure:
        async with app_multi.router.lifespan_context(app_multi):
            pytest.fail("多进程环境下本地 WebSocket 不应启动成功")
    assert isinstance(failure.value.__cause__, WebSocketException)
    assert failure.value.__cause__.error_code == WebSocketErrorCodes.CONFIGURATION
    assert app_multi.state.websocket is None

    # 反向覆盖：YAML=3，环境=1；子进程 WebSocketStep 必须看到 1 并允许启动。
    root_single = config_dir(make_config(3))
    monkeypatch.setenv(env_key, "1")
    assert (
        entry.ServerLauncher.run(
            ["--server", engine, "--env", "test", "--config-dir", str(root_single)]
        )
        == 0
    )
    app_single = StarterServer.create_app(environ=captured[-1][1]["env"], steps=ws_steps)
    async with app_single.router.lifespan_context(app_single):
        assert app_single.state.websocket is not None


@pytest.mark.parametrize("engine", ["granian", "uvicorn"])
def test_bind_runtime_workers_overrides_stale_engine_env_on_reload(config_dir, engine):
    env_key = f"{engine.upper()}_WORKERS"
    root = config_dir(
        {
            "banner": {"enabled": False},
            "server": {"engine": engine, "reload": True},
            engine: {"workers": 3},
        }
    )
    app = StarterServer.create_app(
        base_dir=root,
        environ={env_key: "3", "DUSHAN_SERVER_WORKERS": "1"},
    )
    parsed = app.state.bootstrap.bootstrap_config.get_config(ApplicationSettings)
    assert getattr(parsed, engine).workers == 1
    assert (
        app.state.bootstrap.config_sources[f"{engine}.workers"] == "环境变量 DUSHAN_SERVER_WORKERS"
    )


def test_launcher_skips_database_model_validation_when_framework_module_disabled(
    config_dir, monkeypatch
):
    monkeypatch.delenv("GRANIAN_WORKERS", raising=False)
    monkeypatch.delenv("UVICORN_WORKERS", raising=False)
    monkeypatch.delenv("DUSHAN_SERVER_WORKERS", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused-outside-framework")
    root = config_dir(
        {
            "banner": {"enabled": False},
            "modules": {"packages": ["framework"], "enabled": []},
        }
    )
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(entry.subprocess, "run", fake_run)
    assert (
        entry.ServerLauncher.run(
            ["--server", "granian", "--env", "test", "--config-dir", str(root)]
        )
        == 0
    )
    assert len(calls) == 1

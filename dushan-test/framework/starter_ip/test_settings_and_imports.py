import os
import subprocess
import sys
from datetime import UTC, datetime
from ipaddress import IPv4Network
from pathlib import Path

import pytest
from pydantic import ValidationError

from framework.starter_ip.config.ip_settings import IpSettings
from framework.starter_ip.core.client_ip_resolver import ClientIpResolver

BACKEND_ROOT = Path(__file__).resolve().parents[3] / "dushan-backend"
_HOST_INIT_FAILURE_CODES = frozenset({0xC0000142, -1073741502})


def _current_interpreter() -> str:
    assert sys.executable, "当前解释器路径为空"
    interpreter = os.path.abspath(sys.executable)
    assert Path(interpreter).is_file(), f"当前解释器路径无效：{interpreter}"
    return interpreter


def _run_isolated_import_check(
    backend_root: Path, modules: list[str], *, interpreter: str | None = None
) -> subprocess.CompletedProcess[str]:
    selected_interpreter = _current_interpreter() if interpreter is None else interpreter
    resolved_backend = backend_root.resolve()
    assert (resolved_backend / "framework" / "starter_ip").is_dir(), (
        f"被测后端源码根缺少 starter_ip：{resolved_backend}"
    )
    program = """
import importlib
import pathlib
import sys

backend_root = pathlib.Path(sys.argv[1]).resolve()
expected_package = (backend_root / "framework" / "starter_ip").resolve()

def audit(event, args):
    if event == "socket.connect":
        raise AssertionError("import attempted network access")
    if (
        event == "open"
        and isinstance(args[0], str)
        and args[0].endswith((".xdb", "area.csv", "manifest.json", "area-manifest.json"))
    ):
        raise AssertionError("import opened a large/data resource")

sys.path.insert(0, str(backend_root))
sys.addaudithook(audit)
for name in sys.argv[2:]:
    loaded = importlib.import_module(name)
    origin = loaded.__spec__.origin if loaded.__spec__ is not None else None
    if not origin or origin in {"built-in", "frozen"}:
        raise AssertionError(f"imported module has no source file: {name}")
    resolved_file = pathlib.Path(origin).resolve()
    if not resolved_file.is_relative_to(expected_package):
        raise AssertionError(
            f"module {name} resolved outside tested backend root: {resolved_file} (expected under {expected_package})"
        )
print(len(sys.argv) - 2)
"""
    env = {
        **os.environ,
        "PYTHONPATH": str(resolved_backend),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    return subprocess.run(
        [selected_interpreter, "-B", "-c", program, str(resolved_backend), *modules],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=30,
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("online_timeout_seconds", True),
        ("query_budget_seconds", float("inf")),
        ("query_budget_seconds", 0),
        ("cache_max_size", -1),
        ("online_max_response_bytes", 0),
        ("trusted_proxy_cidrs", ["not-a-cidr"]),
        ("area_csv_path", "relative.csv"),
        ("local_data_dir", ""),
        ("pconline_api_url", "http://example.com/api"),
        ("vore_api_url", "https://secret:password@example.com/api"),
        ("online_providers", ["vore", "vore"]),
    ],
)
def test_settings_enforce_explicit_resource_and_network_boundaries(ip_settings, key, value):
    with pytest.raises(ValidationError):
        ip_settings(**{key: value})


def test_configuration_has_no_code_defaults(ip_settings):
    assert all(field.is_required() for field in IpSettings.model_fields.values())
    settings = ip_settings(cache_max_size=0, unknown_cache_ttl_seconds=0)
    assert settings.cache_max_size == 0


def test_scoped_addresses_and_oversized_headers_are_rejected():
    assert ClientIpResolver.normalize_ip("fe80::1%eth0") is None
    assert (
        ClientIpResolver.resolve_client_ip(
            {"X-Forwarded-For": "8.8.8.8," * 3000}, "10.0.0.1", [IPv4Network("10.0.0.0/8")]
        )
        == "10.0.0.1"
    )
    assert (
        ClientIpResolver.resolve_client_ip(
            {"Forwarded": "for=8.8.8.8"}, None, [IPv4Network("0.0.0.0/0")]
        )
        is None
    )


def test_imports_do_not_open_resources_or_connect_network():
    package = BACKEND_ROOT / "framework" / "starter_ip"
    modules = sorted(
        "framework.starter_ip." + ".".join(path.relative_to(package).with_suffix("").parts)
        for path in package.rglob("*.py")
        if path.name != "__init__.py"
    )
    interpreter = _current_interpreter()
    process = _run_isolated_import_check(BACKEND_ROOT, modules, interpreter=interpreter)
    if (
        process.returncode in _HOST_INIT_FAILURE_CODES
        and not process.stdout.strip()
        and not process.stderr.strip()
    ):
        timestamp = datetime.now(UTC).isoformat()
        pytest.fail(
            f"宿主子进程初始化失败：executable={interpreter} "
            f"returncode={process.returncode} (0xC0000142) time={timestamp} "
            f"node=test_imports_do_not_open_resources_or_connect_network"
        )
    assert process.returncode == 0, process.stdout + process.stderr
    assert int(process.stdout.strip()) == len(modules) >= 15


def test_isolated_import_binds_tested_backend_root_despite_foreign_pythonpath(
    tmp_path, monkeypatch
):
    """子进程在缺失或指向外部目录的 PYTHONPATH 下仍固定解析当前被测后端源码根。"""
    foreign_root = tmp_path / "foreign_backend"
    shadow_module = foreign_root / "framework" / "starter_ip" / "config" / "ip_settings.py"
    shadow_module.parent.mkdir(parents=True)
    shadow_module.write_text("raise RuntimeError('loaded foreign backend')\n", encoding="utf-8")

    monkeypatch.delenv("PYTHONPATH", raising=False)
    without_pythonpath = _run_isolated_import_check(
        BACKEND_ROOT, ["framework.starter_ip.config.ip_settings"]
    )
    assert without_pythonpath.returncode == 0, without_pythonpath.stdout + without_pythonpath.stderr
    assert without_pythonpath.stdout.strip() == "1"

    monkeypatch.setenv("PYTHONPATH", str(foreign_root))
    with_foreign_pythonpath = _run_isolated_import_check(
        BACKEND_ROOT, ["framework.starter_ip.config.ip_settings"]
    )
    assert with_foreign_pythonpath.returncode == 0, (
        with_foreign_pythonpath.stdout + with_foreign_pythonpath.stderr
    )
    assert with_foreign_pythonpath.stdout.strip() == "1"


def test_isolated_import_preserves_symlink_interpreter_path(tmp_path, monkeypatch):
    """子进程解释器保留虚拟环境符号链接路径，不解引用至基础解释器。"""
    base_python = tmp_path / "base" / "python"
    base_python.parent.mkdir(parents=True)
    base_python.write_text("", encoding="utf-8")
    venv_python = tmp_path / "venv" / "python"
    venv_python.parent.mkdir(parents=True)
    venv_python.write_text("", encoding="utf-8")

    monkeypatch.setattr(sys, "executable", str(venv_python))
    original_resolve = Path.resolve

    def resolve_as_symlink(path_self, *args, **kwargs):
        if os.path.abspath(str(path_self)) == os.path.abspath(str(venv_python)):
            return base_python
        return original_resolve(path_self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve_as_symlink)
    seen_commands: list[list[str]] = []

    def fake_run(args, **_kwargs):
        seen_commands.append(args)
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="1\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    result = _run_isolated_import_check(BACKEND_ROOT, ["framework.starter_ip.config.ip_settings"])
    assert result.returncode == 0
    assert seen_commands[0][0] == os.path.abspath(str(venv_python))

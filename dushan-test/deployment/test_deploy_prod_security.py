import importlib.util
import json
import os
import re
import runpy
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path, PureWindowsPath

import pytest
import yaml
from fastapi import FastAPI

from framework.common.enums.application_environment_enum import ApplicationEnvironmentEnum
from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_config.public import ConfigProvider
from framework.starter_websocket.public import WebSocketSettings
from module_infra.router import routers as infra_routers
from module_member.definitions.constants.member_auth_cookie_constants import (
    MemberAuthCookieConstants,
)
from module_member.router import routers as member_routers
from module_system.router import routers as system_routers
from server.config.application_settings import ApplicationSettings
from server.starter_server import StarterServer

ROOT = Path(__file__).resolve().parents[2]
HTTPS_CONF = ROOT / "docker/app/https.conf.template"
HTTPS_ORIGIN_SCRIPT = ROOT / "docker/app/https-origin.sh"
HTTPS_ENTRYPOINT_SCRIPT = ROOT / "docker/app/https-entrypoint.sh"
HTTPS_HEALTHCHECK_SCRIPT = ROOT / "docker/app/https-healthcheck.sh"
FRONTEND_CONF = ROOT / "dushan-frontend/scripts/deploy/default.conf.template"
FRONTEND_DOCKERFILE = ROOT / "dushan-frontend/scripts/deploy/Dockerfile"
FRONTEND_DOCKERIGNORE = ROOT / "dushan-frontend/scripts/deploy/Dockerfile.dockerignore"
FRONTEND_BUILD_SCRIPT = ROOT / "dushan-frontend/scripts/deploy/build-local-docker-image.sh"
BACKEND_DOCKERFILE = ROOT / "dushan-backend/Dockerfile"
COMPOSE = ROOT / "docker/app/compose.yaml"
COMPOSE_HTTPS = ROOT / "docker/app/compose.https.yaml"
MYSQL_COMPOSE = ROOT / "docker/db/mysql/compose.yaml"
MYSQL_MARK_READY = ROOT / "docker/db/mysql/mark-ready.sh"
FTP_ENTRYPOINT = ROOT / "docker/storage/ftp/entrypoint.sh"

SPEC = importlib.util.spec_from_file_location(
    "ai_native_docker_prepare", ROOT / "docker/prepare.py"
)
PREPARE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PREPARE)


_SHELL_CACHE: dict[tuple[str, str], str] = {}
_WSL_LAUNCHER_DIRS = frozenset({"system32", "syswow64", "windowsapps"})


def _is_wsl_launcher_path(raw_path: str, resolved_path: str = "") -> bool:
    """使用 PureWindowsPath 判定路径是否落在 Windows 的 WSL 启动器目录，不依赖宿主平台。"""
    parts = {part.lower() for part in PureWindowsPath(raw_path).parts}
    if resolved_path:
        parts |= {part.lower() for part in PureWindowsPath(resolved_path).parts}
    return bool(_WSL_LAUNCHER_DIRS & parts)


def _validate_windows_shell(name: str, executable: str | None, resolved_path: str = "") -> str:
    if executable is None:
        raise AssertionError(
            f"缺少测试所需的 Git Bash shell：{name}；"
            "请将 Git Bash 的 usr\\bin 放到 PATH 最前面后重跑"
        )

    cache_key = (name, executable)
    if cache_key in _SHELL_CACHE:
        return _SHELL_CACHE[cache_key]

    if _is_wsl_launcher_path(executable, resolved_path):
        raise AssertionError(
            f"Windows 上命中的 {name} 是 WSL 启动器（{executable}），"
            "请将 Git Bash 的 usr\\bin 放到 PATH 最前面后重跑"
        )

    probe = subprocess.run(
        [executable, "-c", "uname -s"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=5,
        check=False,
    )
    kernel = probe.stdout.strip()
    if probe.returncode != 0 or not kernel.upper().startswith(("MSYS", "MINGW")):
        raise AssertionError(
            f"Windows 上命中的 {name} 不是 Git Bash（MSYS/MINGW）：{executable}"
            f"（exit={probe.returncode}, uname -s={kernel!r}）；"
            "请将 Git Bash 的 usr\\bin 放到 PATH 最前面后重跑"
        )
    _SHELL_CACHE[cache_key] = executable
    return executable


def _require_shell(name: str) -> str:
    executable = shutil.which(name)
    if os.name != "nt":
        if executable is None:
            raise AssertionError(f"缺少测试所需的 shell：{name}")
        return executable
    resolved = str(Path(executable).resolve()) if executable is not None else ""
    return _validate_windows_shell(name, executable, resolved)


def _to_posix_path(path: Path) -> str:
    resolved = path.resolve()
    if os.name != "nt":
        return resolved.as_posix()
    drive = resolved.drive.rstrip(":").lower()
    tail = resolved.as_posix().split(":", 1)[1]
    return f"/{drive}{tail}"


def _write_executable(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8", newline="\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _match_nginx_location(uri: str, locations: dict[str, str]) -> str:
    """按 nginx location 优先级（精确 = > 最长前缀 ^~ > 正则 ~ > 最长普通前缀）解析命中的块。"""
    exact_key = f"= {uri}"
    if exact_key in locations:
        return exact_key

    best_prefix_key: str | None = None
    best_prefix_len = -1
    best_is_stop_regex = False
    for header in locations:
        if header.startswith("^~ "):
            prefix = header[3:].strip()
            if uri.startswith(prefix) and len(prefix) > best_prefix_len:
                best_prefix_key = header
                best_prefix_len = len(prefix)
                best_is_stop_regex = True
        elif not header.startswith(("= ", "~ ", "~* ")):
            prefix = header.strip()
            if uri.startswith(prefix) and len(prefix) > best_prefix_len:
                best_prefix_key = header
                best_prefix_len = len(prefix)
                best_is_stop_regex = False

    if best_prefix_key is not None and best_is_stop_regex:
        return best_prefix_key

    for header in locations:
        if header.startswith("~ "):
            pattern = header[2:].strip()
            if re.search(pattern, uri):
                return header
        elif header.startswith("~* "):
            pattern = header[3:].strip()
            if re.search(pattern, uri, re.IGNORECASE):
                return header

    assert best_prefix_key is not None, f"路径未命中任何 nginx location：{uri}"
    return best_prefix_key


def _extract_blocks(text: str, keyword: str) -> list[tuple[str, str]]:
    """按花括号配对提取 nginx 指定块（如 server、location 或 map）。"""
    blocks: list[tuple[str, str]] = []
    pattern = re.compile(rf"(?m)^[ \t]*{keyword}\b([^{{\n]*)\{{")
    pos = 0
    while True:
        match = pattern.search(text, pos)
        if not match:
            break
        header = match.group(1).strip()
        start = match.end()
        depth = 1
        index = start
        while index < len(text) and depth > 0:
            if text[index] == "{":
                depth += 1
            elif text[index] == "}":
                depth -= 1
            index += 1
        assert depth == 0, f"未闭合的 nginx {keyword} 块：{header}"
        blocks.append((header, text[start : index - 1]))
        pos = index
    return blocks


def _dockerfile_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text("utf-8").replace("\\\n", " ").splitlines():
        if line.startswith("ENV "):
            values.update(token.split("=", 1) for token in shlex.split(line[4:]))
    return values


def test_default_environment_is_prod_and_docs_disabled(tmp_path, monkeypatch):
    backend_env = _dockerfile_env(BACKEND_DOCKERFILE)
    assert backend_env["SERVER_ENV"] == "prod"

    compose = yaml.safe_load(COMPOSE.read_text("utf-8"))
    assert compose["services"]["backend"]["environment"]["SERVER_ENV"] == "${NATIVE_APP_ENV:-prod}"

    monkeypatch.chdir(tmp_path)
    output = tmp_path / "Temp" / "docker-runtime"
    PREPARE.Prepare.prepare(output, "https://admin.example.com")
    provider = BootstrapConfigProvider.load(output / "application", environ={})
    application = provider.get_config(ApplicationSettings)
    assert application.server.env == ApplicationEnvironmentEnum.PRODUCTION
    assert application.server.docs_enabled is False

    app = StarterServer.create_app(base_dir=ROOT / "dushan-backend", app_env="prod", environ={})
    assert app.docs_url is None
    assert app.redoc_url is None
    assert app.openapi_url is None


def test_nginx_templates_proxy_admin_member_api_and_do_not_proxy_docs():
    https_servers = _extract_blocks(HTTPS_CONF.read_text("utf-8"), "server")
    tls_servers = [body for _, body in https_servers if "listen 443 ssl;" in body]
    assert len(tls_servers) == 1
    tls_head = tls_servers[0].split("location ", 1)[0]
    assert "proxy_set_header Host $http_host;" in tls_head
    assert "proxy_set_header X-Forwarded-Proto https;" in tls_head
    assert "proxy_cache off;" in tls_head
    assert "proxy_redirect off;" in tls_head

    https_locations = dict(_extract_blocks(tls_servers[0], "location"))
    assert "proxy_pass http://backend:48080;" in https_locations["^~ /admin-api/"]
    assert "proxy_pass http://backend:48080;" in https_locations["^~ /app-api/"]
    assert "proxy_pass http://backend:48080;" in https_locations["^~ /api/"]
    assert "return 308 ${NATIVE_PUBLIC_ORIGIN}/admin-api/;" in https_locations["= /admin-api"]
    assert "return 308 ${NATIVE_PUBLIC_ORIGIN}/app-api/;" in https_locations["= /app-api"]
    assert "proxy_pass http://frontend:8080;" in https_locations["/"]
    for pattern in https_locations:
        assert not re.search(r"docs|redoc|openapi", pattern, re.I), f"公网暴露文档路径：{pattern}"

    frontend_servers = _extract_blocks(FRONTEND_CONF.read_text("utf-8"), "server")
    assert len(frontend_servers) == 1
    frontend_head = frontend_servers[0][1].split("location ", 1)[0]
    assert "absolute_redirect off;" in frontend_head
    frontend_locations = dict(_extract_blocks(frontend_servers[0][1], "location"))
    assert "return 308 /admin-api/;" in frontend_locations["= /admin-api"]
    assert "return 308 /app-api/;" in frontend_locations["= /app-api"]
    for prefix in ("^~ /admin-api/", "^~ /app-api/", "^~ /api/"):
        block = frontend_locations[prefix]
        assert "proxy_pass ${API_UPSTREAM};" in block
        assert "proxy_set_header Host $http_host;" in block
        assert "proxy_cache off;" in block
        assert "proxy_redirect off;" in block
    assert "proxy_set_header Host $http_host;" in frontend_locations["= /api"]
    for pattern in frontend_locations:
        assert not re.search(r"docs|redoc|openapi", pattern, re.I), (
            f"前端模板暴露文档路径：{pattern}"
        )


def test_proxy_location_precedence_covers_member_api_public_files_and_spa():
    https_servers = _extract_blocks(HTTPS_CONF.read_text("utf-8"), "server")
    tls_servers = [body for _, body in https_servers if "listen 443 ssl;" in body]
    https_locations = dict(_extract_blocks(tls_servers[0], "location"))
    frontend_locations = dict(
        _extract_blocks(
            _extract_blocks(FRONTEND_CONF.read_text("utf-8"), "server")[0][1], "location"
        )
    )

    app = FastAPI()
    for router in (*system_routers, *infra_routers, *member_routers):
        app.include_router(router)
    registered_paths = set(app.openapi()["paths"])
    assert "/app-api/member/auth/password-policy" in registered_paths
    assert "/app-api/member/auth/login" in registered_paths
    assert "/app-api/infra/file/avatar-upload" in registered_paths
    assert "/admin-api/infra/file/{config_id}/get/{path}" in registered_paths
    assert MemberAuthCookieConstants.REFRESH_COOKIE_PATH.startswith("/app-api/")
    assert MemberAuthCookieConstants.SOCIAL_BINDING_COOKIE_PATH.startswith("/app-api/")

    for path in registered_paths:
        expected_location = "^~ /app-api/" if path.startswith("/app-api/") else "^~ /admin-api/"
        for label, locations in (("https", https_locations), ("frontend", frontend_locations)):
            assert _match_nginx_location(path, locations) == expected_location, (label, path)

    for label, locations in (("https", https_locations), ("frontend", frontend_locations)):
        assert (
            _match_nginx_location("/app-api/member/auth/password-policy", locations)
            == "^~ /app-api/"
        ), label
        assert _match_nginx_location("/app-api/member/auth/login", locations) == "^~ /app-api/", (
            label
        )
        assert (
            _match_nginx_location("/app-api/infra/file/avatar-upload", locations) == "^~ /app-api/"
        ), label
        assert (
            _match_nginx_location(
                "/admin-api/infra/file/10300000040001/get/avatar/u1.png", locations
            )
            == "^~ /admin-api/"
        ), label
        assert _match_nginx_location("/api/ws", locations) == "= /api/ws", label
        assert _match_nginx_location("/docs", locations) == "/", label
        assert _match_nginx_location("/member/user", locations) == "/", label


@pytest.fixture
def start_app(tmp_path, monkeypatch):
    """Run the shipping shell and real config model, substituting only Docker I/O."""
    monkeypatch.chdir(tmp_path)
    stub = tmp_path / "bin"
    stub.mkdir()
    _write_executable(stub / "python3", '#!/bin/sh\nexec "$TEST_PYTHON" "$@"\n')
    _write_executable(
        stub / "docker",
        r"""#!/bin/sh
set -eu
printf '%s %s\n' "$NATIVE_PUBLIC_ORIGIN" "$*" >> "$TRACE"
case "$*" in
    *" config --services")
        printf '%s\n' backend frontend redis
        case "$*" in *compose.https.yaml*) echo https ;; esac
        case "$*" in *compose.gateway.yaml*) echo gateway ;; esac ;;
    *" ps --all --quiet gateway")
        if grep -q ' backend python ' "$TRACE"; then
            case "$SCENARIO" in
                shrink) echo gw1; exit 0 ;;
                grow) printf '%s\n' gw1 gw2 gw3; exit 0 ;;
                replace) printf '%s\n' gw1 gw3; exit 0 ;;
                reorder) printf '%s\n' gw2 gw1; exit 0 ;;
            esac
        fi
        count=2
        if [ -f "$LIVE_CONFIG/scale" ]; then count=$(cat "$LIVE_CONFIG/scale"); fi
        if [ "$FAILURES" = missing ] && [ -d "$LIVE_CONFIG" ]; then count=1; fi
        n=1
        while [ "$n" -le "$count" ]; do echo "gw$n"; n=$((n + 1)); done
        case "$SCENARIO" in oneoff|active_oneoff) echo run1 ;; esac ;;
    *" ps --all --orphans "*)
        if [ "$SCENARIO" = direct_restart ] && [ -d "$LIVE_CONFIG" ]; then
            echo "gateway gw1 restarting"
        else
            echo "gateway gw1 $OLD_GATEWAY"
        fi ;;
    "exec "*)
        if [ "$SCENARIO:$2" = late:gw2 ] && grep -q ' backend python ' "$TRACE"; then exit 1; fi
        case " $FAILURES " in *" $2 "*) exit 1 ;; esac
        [ "$2" != run1 ] ;;
    "inspect "*)
        format=$3
        shift 3
        for id do
            case "$format" in
                *com.docker.compose.oneoff*)
                    case "$SCENARIO:$id" in
                        oneoff:run1) echo 'run1 True exited' ;;
                        active_oneoff:run1) echo 'run1 True running' ;;
                        *:gw2) # A stopped formal replica must retain its place on the first start.
                            if [ -d "$LIVE_CONFIG" ]; then echo 'gw2 False running'
                            else echo 'gw2 False exited'; fi ;;
                        *) echo "$id False running" ;;
                    esac ;;
                *)
                    octet=${id#gw}
                    if [ "$SCENARIO:$id" = replace:gw3 ]; then octet=2; fi
                    if [ "$SCENARIO:$id" = address:gw2 ] && grep -q ' backend python ' "$TRACE"; then
                        octet=9
                    fi
                    case "$format" in *'{{.Id}}='*) printf '%s=' "$id" ;; esac
                    echo "192.0.2.$octet:8080" ;;
            esac
        done ;;
    *" frontend nginx -T")
        echo 'map "'"$NATIVE_IM_WS_MODE"':$ws_group" $ws_allowed'
        echo 'proxy_pass http://backend:48080;' ;;
    *" https nginx -T")
        echo 'map "'"$NATIVE_IM_WS_MODE"':$ws_group" $ws_upstream'
        echo 'proxy_pass http://$ws_upstream;'
        echo 'zone im_gateway 64k;'
        echo 'resolver 127.0.0.11 valid=2s ipv6=off;'
        echo 'server gateway:8080 resolve;' ;;
    *" backend python "*ConfigProvider*)
        while [ "$1" != python ]; do shift; done
        shift
        exec "$TEST_PYTHON" "$@" ;;
    *" getent hosts "*) echo "192.0.2.1 service" ;;
    *" curl "*"%header"*)
        case "$SCENARIO:$*" in
            late:*im-service_1|late:*im-member_1) printf '503 192.0.2.2:8080'; exit 0 ;;
            late:*|shrink:*|grow:*|replace:*|address:*) target="$EXPECTED_TARGET" ;;
            *"audience=im-member&"*) target="$MEMBER_TARGET" ;;
            *) target="$EXPECTED_TARGET" ;;
        esac
        printf '403 %s' "$target" ;;
    *" https sh "*|*" backend python "*) echo 403 ;;
    *" up -d "*)
        # A running backend keeps the settings loaded at container creation.
        case " $* " in
            *" --force-recreate "*) ;;
            *) [ ! -d "$LIVE_CONFIG" ] || exit 0 ;;
        esac
        mkdir -p "$LIVE_CONFIG"
        for arg do
            case "$arg" in
                gateway=*)
                    echo "${arg#gateway=}" > "$LIVE_CONFIG/scale.tmp"
                    mv "$LIVE_CONFIG/scale.tmp" "$LIVE_CONFIG/scale" ;;
            esac
        done
        cp "$MOUNTED_CONFIG"/application*.yaml "$LIVE_CONFIG/"
        exit "$UP_EXIT" ;;
    *) exit 9 ;;
esac
""",
    )
    runtime = tmp_path / "Temp" / "runtime"
    trace = tmp_path / "calls.txt"

    def run(
        origin,
        *,
        prepared="https://admin.example.com",
        mode="direct",
        misroute=False,
        failures="",
        up_exit=0,
        old_gateway="exited",
        scenario="normal",
    ):
        if not runtime.exists():
            monkeypatch.setenv("NATIVE_IM_WS_MODE", mode)
            (runtime / "application").mkdir(parents=True)
            PREPARE.Prepare.application(
                ROOT, runtime, {"mysql-password": "test", "redis-password": "test"}, prepared
            )
        target = "192.0.2.1:8080" if mode == "gateway" else "192.0.2.1:48080"
        member_target = "192.0.2.2:8080" if mode == "gateway" else target
        env = {
            **os.environ,
            "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}",
            "TEST_PYTHON": Path(sys.executable).as_posix(),
            "PYTHONPATH": str(ROOT / "dushan-backend"),
            "DUSHAN_CONFIG_DIR": str(runtime / "application"),
            "MOUNTED_CONFIG": _to_posix_path(runtime / "application"),
            "LIVE_CONFIG": _to_posix_path(tmp_path / "running"),
            "SERVER_ENV": "prod",
            "NATIVE_IM_WS_MODE": mode,
            "TRACE": _to_posix_path(trace),
            "EXPECTED_TARGET": target,
            "MEMBER_TARGET": "192.0.2.1:48080" if misroute else member_target,
            "FAILURES": failures,
            "UP_EXIT": str(up_exit),
            "OLD_GATEWAY": old_gateway,
            "SCENARIO": scenario,
        }
        if origin is None:
            env.pop("NATIVE_PUBLIC_ORIGIN", None)
        else:
            env["NATIVE_PUBLIC_ORIGIN"] = origin
        trace.write_text("", encoding="utf-8")
        result = subprocess.run(
            [_require_shell("sh"), _to_posix_path(COMPOSE.with_name("start.sh"))],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
            check=False,
        )
        return result, trace.read_text(encoding="utf-8")

    return run


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("HtTpS://Admin.Example.Com:18443/", "https://admin.example.com:18443"),
        ("HTTPS://Admin.Example.Com:443/", "https://admin.example.com"),
        ("HTTP://LOCALHOST:80/", "http://localhost"),
        ("http://127.0.0.1:18080/", "http://127.0.0.1:18080"),
        ("http://[::1]:80/", "http://[::1]"),
    ],
)
def test_start_app_canonical_direct_origin(start_app, raw, canonical):
    result, calls = start_app(raw, prepared=canonical)
    assert result.returncode == 0, result.stderr
    first = calls.splitlines()[0]
    assert first.startswith(canonical + " compose ")
    assert ("compose.https.yaml" in first) == canonical.startswith("https://")
    assert "compose.gateway.yaml" not in first
    for audience in ("im", "im-service", "im-member"):
        assert f"audience={audience}&" in calls
    assert f"Origin: {canonical}" in calls


@pytest.mark.parametrize(
    "origin",
    [
        None,
        "",
        "ftp://admin.example.com",
        "http://admin.example.com",
        "https://admin.example.com/path",
    ],
)
def test_start_app_rejects_invalid_origin_before_compose(start_app, origin):
    result, calls = start_app(origin)
    assert result.returncode != 0 and "NATIVE_PUBLIC_ORIGIN" in result.stderr
    assert calls == ""


def test_start_app_rejects_stale_runtime_origin(start_app):
    ok, _ = start_app("https://admin.example.com", mode="gateway")
    assert ok.returncode == 0, ok.stderr
    changed, _ = start_app("https://new.example.com", mode="gateway")
    assert changed.returncode != 0 and "allowed_origins" in changed.stderr
    assert "IM ready" not in changed.stdout


@pytest.mark.parametrize(
    ("mode", "origin"),
    [
        ("gateway", "https://new.example.com"),
        ("direct", "https://new.example.com"),
        ("direct", "http://localhost:18080"),
    ],
)
def test_start_app_reloads_backend_after_mounted_origin_edit(start_app, tmp_path, mode, origin):
    def running_origins():
        provider = BootstrapConfigProvider.load(tmp_path / "running", app_env="prod", environ={})
        return ConfigProvider.resolve_model(provider, WebSocketSettings).allowed_origins

    old = "https://old.example.com"
    failed, _ = start_app(origin, prepared=old, mode=mode)
    assert failed.returncode != 0 and "websocket.allowed_origins" in failed.stderr
    assert running_origins() == (old,)

    # Keep the project, service settings and public origin unchanged. Edit only the mount.
    profile = tmp_path / "Temp" / "runtime" / "application" / "application-prod.yaml"
    config = yaml.safe_load(profile.read_text(encoding="utf-8"))
    config["config"] = {"models": {"websocket": {"allowed_origins": [origin]}}}
    staged = profile.with_suffix(".tmp")
    staged.write_text(yaml.safe_dump(config), encoding="utf-8")
    staged.replace(profile)

    retry, calls = start_app(origin, mode=mode)
    assert retry.returncode == 0 and "IM ready" in retry.stdout, retry.stderr
    assert origin in running_origins()
    up = shlex.split(next(line for line in calls.splitlines() if " up -d " in line))
    assert "--wait" in up and "backend" in up
    assert ("gateway" in up) == (mode == "gateway")
    assert "mysql" not in up and "redis" not in up


def test_start_app_uses_effective_websocket_origins(start_app, monkeypatch):
    monkeypatch.setenv("WEBSOCKET_ALLOWED_ORIGINS", '["https://new.example.com"]')
    old, _ = start_app("https://admin.example.com", mode="gateway")
    assert old.returncode != 0 and "allowed_origins" in old.stderr
    new, _ = start_app("https://new.example.com", mode="gateway")
    assert new.returncode == 0, new.stderr


def test_start_app_rejects_wrong_member_target_despite_403(start_app):
    result, calls = start_app("https://admin.example.com", mode="gateway", misroute=True)
    assert result.returncode != 0 and "im-member" in result.stderr
    assert "Origin: http://tauri.localhost" in calls
    assert "IM ready" not in result.stdout


@pytest.mark.parametrize(
    ("failures", "up_exit", "expected"),
    [("gw2", 0, "gw2"), ("gw1 gw2", 1, "gw1 gw2"), ("missing", 0, "expected=2 actual=1")],
)
def test_start_checks_all_gateways_even_after_compose_wait_failure(
    start_app, failures, up_exit, expected
):
    result, calls = start_app(
        "https://admin.example.com", mode="gateway", failures=failures, up_exit=up_exit
    )
    assert result.returncode != 0 and "IM ready" not in result.stdout
    assert "gateway_ready" in result.stderr and expected in result.stderr
    assert "--scale gateway=2" in calls
    assert "exec gw1 dushan-gateway probe" in calls
    if failures != "missing":
        assert "exec gw2 dushan-gateway probe" in calls


def test_direct_requires_explicit_gateway_stop_before_recreating_backend(start_app):
    result, calls = start_app("https://admin.example.com", old_gateway="restarting")
    assert result.returncode != 0 and "stop_gateway_before_direct" in result.stderr
    assert " up -d " not in calls


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("late", ("gw2",)),
        ("shrink", ("removed=gw2=", "expected=2 actual=1")),
        ("grow", ("added=gw3=", "expected=2 actual=3")),
        ("replace", ("removed=gw2=", "added=gw3=")),
        ("address", ("removed=gw2=192.0.2.2:8080", "added=gw2=192.0.2.9:8080")),
    ],
)
def test_start_rechecks_gateways_after_handshakes(start_app, scenario, expected):
    result, calls = start_app("https://admin.example.com", mode="gateway", scenario=scenario)
    assert result.returncode != 0 and "IM ready" not in result.stdout
    assert "gateway_ready" in result.stderr and all(item in result.stderr for item in expected)
    final = calls[calls.rindex("audience=im-member&") :]
    assert "exec gw1 dushan-gateway probe" in final
    if scenario == "late":
        assert "im-service_2" in calls and "im-member_2" in calls
        assert "exec gw2 dushan-gateway probe" in final


def test_start_rejects_direct_restart_after_handshakes(start_app):
    result, calls = start_app("https://admin.example.com", scenario="direct_restart")
    assert result.returncode != 0 and "IM ready" not in result.stdout
    assert "stop_gateway_before_direct" in result.stderr
    assert calls.rindex("ps --all --orphans") > calls.rindex("audience=im-member&")


@pytest.mark.parametrize("scenario", ["oneoff", "reorder"])
def test_start_probes_only_formal_gateways_in_any_order(start_app, scenario):
    result, calls = start_app("https://admin.example.com", mode="gateway", scenario=scenario)
    assert result.returncode == 0 and "IM ready" in result.stdout, result.stderr
    assert "--scale gateway=2" in calls
    for gateway in ("gw1", "gw2"):
        assert calls.count(f"exec {gateway} dushan-gateway probe") == 2
    assert "exec run1 " not in calls
    assert not any("run1" in line for line in calls.splitlines() if ".NetworkSettings" in line)


def test_start_rejects_active_oneoff_before_recreating_backend(start_app):
    result, calls = start_app("https://admin.example.com", mode="gateway", scenario="active_oneoff")
    assert result.returncode != 0 and "IM ready" not in result.stdout
    assert "unexpected_gateway" in result.stderr and "run1" in result.stderr
    assert " up -d " not in calls


def test_start_twice_preserves_two_replicas_with_exited_oneoff(start_app):
    runs = [
        start_app("https://admin.example.com", mode="gateway", scenario="oneoff") for _ in range(2)
    ]
    assert [re.findall(r"--scale gateway=(\d+)", calls) for _, calls in runs] == [["2"], ["2"]]
    for result, _ in runs:
        assert result.returncode == 0 and "IM ready" in result.stdout, result.stderr


def test_gateway_private_listeners_and_secret_bindings():
    services = yaml.safe_load(COMPOSE.with_name("compose.gateway.yaml").read_text("utf-8"))[
        "services"
    ]
    assert "gateway" not in yaml.safe_load(COMPOSE.read_text("utf-8"))["services"]
    gateway = services["gateway"]
    assert gateway["read_only"] is True
    assert "ports" not in gateway and "container_name" not in gateway
    assert set(gateway["secrets"]) == {
        "im-token",
        "im-signing",
        "im-ca",
        "im-client-cert",
        "im-client-key",
        "im-redis",
    }
    assert set(services["backend"]["secrets"]) == {"im-token", "im-signing"}
    assert set(services["https"]["secrets"]) == {"im-ca", "im-server-cert", "im-server-key"}
    assert "secrets" not in services["frontend"]
    assert set(gateway["depends_on"]) == {"https", "backend", "redis"}
    assert all(dep["condition"] == "service_healthy" for dep in gateway["depends_on"].values())
    internal = COMPOSE.with_name("im-internal.conf").read_text("utf-8")
    assert "ssl_verify_client on;" in internal and "proxy_next_upstream off;" in internal
    assert set(re.findall(r"location = (\S+)", internal)) == {
        "/internal/im/ws/check",
        "/internal/im/ws/consume",
    }
    for path in (HTTPS_CONF, FRONTEND_CONF):
        text = path.read_text("utf-8")
        assert "location ^~ /internal/ { return 404; }" in text
        ws = dict(_extract_blocks(text, "location"))["= /api/ws"]
        assert "proxy_next_upstream off;" in ws
        assert "access_log off;" in ws and "error_log /dev/null;" in ws
        for _, server in _extract_blocks(text, "server"):
            settings = server.split("location ", 1)[0]
            assert "error_log /dev/null;" in settings
            if path == HTTPS_CONF:
                assert "access_log off;" in settings
            else:
                assert "log_format native_status '$status $request_time';" in text
                assert "access_log /var/log/nginx/access.log native_status;" in settings
    assert "zone im_gateway " in internal
    assert "resolver 127.0.0.11 " in internal
    assert "server gateway:8080 resolve;" in internal


def test_https_template_enforces_canonical_origin_redirect_hsts_and_live_probe():
    text = HTTPS_CONF.read_text("utf-8")
    servers = _extract_blocks(text, "server")
    http_servers = [body for _, body in servers if "listen 80;" in body]
    tls_servers = [body for _, body in servers if "listen 443 ssl;" in body]
    assert len(http_servers) == 1
    assert len(tls_servers) == 1
    assert "server_name ${NATIVE_SERVER_NAME};" in http_servers[0]
    assert "return 301 ${NATIVE_PUBLIC_ORIGIN}$request_uri;" in http_servers[0]
    assert "https://$server_name$request_uri" not in http_servers[0]

    maps = dict(_extract_blocks(text, "map"))
    assert "'nosniff'" in maps["$upstream_http_x_content_type_options $resp_x_content_type_options"]
    assert "'DENY'" in maps["$upstream_http_x_frame_options $resp_x_frame_options"]
    assert (
        "'strict-origin-when-cross-origin'"
        in maps["$upstream_http_referrer_policy $resp_referrer_policy"]
    )

    server_head = tls_servers[0].split("location ", 1)[0]
    assert (
        'add_header Strict-Transport-Security "max-age=${NATIVE_HSTS_MAX_AGE}" always;'
        in server_head
    )
    assert "add_header X-Content-Type-Options $resp_x_content_type_options always;" in server_head
    assert "add_header X-Frame-Options $resp_x_frame_options always;" in server_head
    assert "add_header Referrer-Policy $resp_referrer_policy always;" in server_head

    compose_https = yaml.safe_load(COMPOSE_HTTPS.read_text("utf-8"))
    https_service = compose_https["services"]["https"]
    environment = https_service["environment"]
    assert environment["NATIVE_PUBLIC_ORIGIN"].startswith("${NATIVE_PUBLIC_ORIGIN:?")
    assert "NATIVE_SERVER_NAME" not in environment
    assert environment["NATIVE_HSTS_MAX_AGE"] == "${NATIVE_HSTS_MAX_AGE:-15552000}"
    assert (
        environment["NGINX_ENVSUBST_FILTER"]
        == "^(NATIVE_PUBLIC_ORIGIN|NATIVE_SERVER_NAME|NATIVE_HSTS_MAX_AGE|NATIVE_IM_WS_MODE)$"
    )
    assert https_service["entrypoint"] == ["/bin/sh", "/usr/local/bin/https-entrypoint.sh"]
    assert https_service["healthcheck"]["test"] == [
        "CMD",
        "/bin/sh",
        "/usr/local/bin/https-healthcheck.sh",
    ]
    ports = https_service["ports"]
    assert any(str(port).endswith(":80") for port in ports)
    assert any(str(port).endswith(":443") for port in ports)


@pytest.mark.parametrize(
    ("raw_origin", "expected_origin", "expected_server_name"),
    [
        ("https://admin.example.com", "https://admin.example.com", "admin.example.com"),
        ("https://admin.example.com/", "https://admin.example.com", "admin.example.com"),
        ("https://admin.example.com:443", "https://admin.example.com", "admin.example.com"),
        ("HTTPS://Admin.Example.Com:443/", "https://admin.example.com", "admin.example.com"),
        (
            "HtTpS://Admin.Example.Com:18443/",
            "https://admin.example.com:18443",
            "admin.example.com",
        ),
        ("https://admin.example.com:08443", "https://admin.example.com:8443", "admin.example.com"),
        ("https://127.0.0.1:18443", "https://127.0.0.1:18443", "127.0.0.1"),
        ("https://[::1]:18443", "https://[::1]:18443", "[::1]"),
        ("https://[::1]:443", "https://[::1]", "[::1]"),
        ("https://[0:0:0:0:0:0:0:1]:18443", "https://[::1]:18443", "[::1]"),
        ("https://[2001:0DB8::1]:18443", "https://[2001:db8::1]:18443", "[2001:db8::1]"),
        ("https://[::ffff:127.0.0.1]:18443", "https://[::ffff:7f00:1]:18443", "[::ffff:7f00:1]"),
        ("https://foo.123a:18443", "https://foo.123a:18443", "foo.123a"),
    ],
)
def test_https_origin_script_canonicalizes_valid_origins(
    raw_origin, expected_origin, expected_server_name
):
    sh_exe = _require_shell("sh")
    script_posix = _to_posix_path(HTTPS_ORIGIN_SCRIPT)
    env = {
        **os.environ,
        "NATIVE_PUBLIC_ORIGIN": raw_origin,
        "NATIVE_HSTS_MAX_AGE": "15552000",
    }
    completed = subprocess.run(
        [
            sh_exe,
            "-c",
            f'. "{script_posix}" && resolve_https_origin && printf "%s\\n%s\\n" "$NATIVE_PUBLIC_ORIGIN" "$NATIVE_SERVER_NAME"',
        ],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.splitlines() == [expected_origin, expected_server_name]


@pytest.mark.parametrize(
    ("raw_origin", "hsts_max_age"),
    [
        ("", "15552000"),
        ("http://localhost:18080", "15552000"),
        ("http://admin.example.com", "15552000"),
        ("https://admin.example.com/path", "15552000"),
        ("https://admin.example.com//", "15552000"),
        ("https://user:pass@admin.example.com", "15552000"),
        ("https://admin.example.com?a=1", "15552000"),
        ("https://admin.example.com#frag", "15552000"),
        ("https://admin.example.com:", "15552000"),
        ("https://admin.example.com:0", "15552000"),
        ("https://admin.example.com:65536", "15552000"),
        ("https://admin.example.com:abc", "15552000"),
        ("https://foo.123", "15552000"),
        ("https://foo.0X", "15552000"),
        ("https://admin.0x123", "15552000"),
        ("https://a\\x62.com", "15552000"),
        ("https://admin.example.com\n", "15552000"),
        ("https://999.999.999.999", "15552000"),
        ("https://127.0.0.01", "15552000"),
        ("https://admin;evil.com", "15552000"),
        ("https://[::1%eth0]:18443", "15552000"),
        ("https://中文.example.com", "15552000"),
        ("https://bücher.example.com", "15552000"),
        ("https://admin.example.com:18443", "abc"),
        ("https://admin.example.com:18443", ""),
    ],
)
def test_https_entrypoint_rejects_invalid_origin_or_hsts_before_nginx(raw_origin, hsts_max_age):
    assert HTTPS_ENTRYPOINT_SCRIPT.is_file()
    sh_exe = _require_shell("sh")
    entrypoint_posix = _to_posix_path(HTTPS_ENTRYPOINT_SCRIPT)
    env = {
        **os.environ,
        "NATIVE_PUBLIC_ORIGIN": raw_origin,
        "NATIVE_HSTS_MAX_AGE": hsts_max_age,
    }
    completed = subprocess.run(
        [sh_exe, entrypoint_posix, "nginx", "-g", "daemon off;"],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert completed.returncode != 0
    assert "No such file" not in completed.stderr
    assert "NATIVE_PUBLIC_ORIGIN" in completed.stderr or "NATIVE_HSTS_MAX_AGE" in completed.stderr


def test_https_healthcheck_verifies_redirect_port_hsts_and_member_json(tmp_path):
    sh_exe = _require_shell("sh")
    healthcheck_posix = _to_posix_path(HTTPS_HEALTHCHECK_SCRIPT)
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    _write_executable(
        stub_bin / "curl",
        """#!/bin/sh
set -eu
headers=""
url=""
while [ $# -gt 0 ]; do
    case "$1" in
        -D) headers="$2"; shift 2 ;;
        -o|-w|-H|--max-time|--connect-to) shift 2 ;;
        -sS|-k|--tlsv1.2) shift ;;
        *) url="$1"; shift ;;
    esac
done
case "$url" in
    http://127.0.0.1:80/*)
        printf 'HTTP/1.1 %s Moved\\r\\nLocation: %s\\r\\n\\r\\n' "$STUB_HTTP_STATUS" "$STUB_LOCATION" > "$headers"
        printf '%s' "$STUB_HTTP_STATUS"
        ;;
    https://*:443/)
        printf 'HTTP/1.1 %s OK\\r\\nStrict-Transport-Security: %s\\r\\nContent-Type: text/html\\r\\n\\r\\n' "$STUB_FRONT_STATUS" "$STUB_HSTS" > "$headers"
        printf '%s' "$STUB_FRONT_STATUS"
        ;;
    https://*:443/app-api/member/auth/password-policy)
        printf 'HTTP/1.1 %s OK\\r\\nStrict-Transport-Security: %s\\r\\nContent-Type: %s\\r\\n\\r\\n' "$STUB_APP_STATUS" "$STUB_HSTS" "$STUB_APP_CT" > "$headers"
        printf '%s' "$STUB_APP_STATUS"
        ;;
    *)
        echo "unexpected url: $url" >&2
        exit 2
        ;;
esac
""",
    )
    base_env = {
        **os.environ,
        "PATH": f"{stub_bin}{os.pathsep}{os.environ['PATH']}",
        "NATIVE_PUBLIC_ORIGIN": "HTTPS://Admin.Example.Com:18443/",
        "NATIVE_HSTS_MAX_AGE": "15552000",
        "NATIVE_IM_WS_MODE": "direct",
        "STUB_HTTP_STATUS": "301",
        "STUB_LOCATION": "https://admin.example.com:18443/health-probe?check=1",
        "STUB_FRONT_STATUS": "200",
        "STUB_APP_STATUS": "200",
        "STUB_APP_CT": "application/json; charset=utf-8",
        "STUB_HSTS": "max-age=15552000",
    }

    ok = subprocess.run(
        [sh_exe, healthcheck_posix],
        env=base_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert ok.returncode == 0, ok.stderr

    # 1. 跳转丢失非标准端口 18443 时必须判不健康。
    dropped_port = subprocess.run(
        [sh_exe, healthcheck_posix],
        env={**base_env, "STUB_LOCATION": "https://admin.example.com/health-probe?check=1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert dropped_port.returncode != 0

    # 2. /app-api/ 回落到 SPA HTML 时必须判不健康。
    spa_html = subprocess.run(
        [sh_exe, healthcheck_posix],
        env={**base_env, "STUB_APP_CT": "text/html; charset=utf-8"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert spa_html.returncode != 0

    # 3. 缺少预期 HSTS 响应头时必须判不健康。
    missing_hsts = subprocess.run(
        [sh_exe, healthcheck_posix],
        env={**base_env, "STUB_HSTS": ""},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert missing_hsts.returncode != 0

    # 4. 端口 80 返回非 301 时必须判不健康。
    not_redirect = subprocess.run(
        [sh_exe, healthcheck_posix],
        env={**base_env, "STUB_HTTP_STATUS": "200"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert not_redirect.returncode != 0

    # 5. 标准端口 :443 规范化后不得携带 :443 或容器宿主映射端口。
    std_ok = subprocess.run(
        [sh_exe, healthcheck_posix],
        env={
            **base_env,
            "NATIVE_PUBLIC_ORIGIN": "https://admin.example.com:443",
            "STUB_LOCATION": "https://admin.example.com/health-probe?check=1",
        },
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert std_ok.returncode == 0, std_ok.stderr

    std_wrong_port = subprocess.run(
        [sh_exe, healthcheck_posix],
        env={
            **base_env,
            "NATIVE_PUBLIC_ORIGIN": "https://admin.example.com:443",
            "STUB_LOCATION": "https://admin.example.com:443/health-probe?check=1",
        },
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert std_wrong_port.returncode != 0


def test_shell_scripts_use_pure_lf_and_pass_syntax_check():
    sh_exe = _require_shell("sh")
    bash_exe = _require_shell("bash")
    sh_scripts = (
        ROOT / "docker/app/start.sh",
        ROOT / "dushan-frontend/scripts/deploy/05-require-api-upstream.sh",
        HTTPS_ORIGIN_SCRIPT,
        HTTPS_ENTRYPOINT_SCRIPT,
        HTTPS_HEALTHCHECK_SCRIPT,
        MYSQL_MARK_READY,
        FTP_ENTRYPOINT,
    )
    for script in sh_scripts:
        assert b"\r\n" not in script.read_bytes(), script
        res = subprocess.run(
            [sh_exe, "-n", _to_posix_path(script)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        assert res.returncode == 0, (script, res.stderr)

    assert b"\r\n" not in FRONTEND_BUILD_SCRIPT.read_bytes()
    bash_res = subprocess.run(
        [bash_exe, "-n", _to_posix_path(FRONTEND_BUILD_SCRIPT)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert bash_res.returncode == 0, bash_res.stderr


def test_require_shell_rejects_wsl_launcher_and_non_git_bash_on_windows(monkeypatch):
    # 使用 PureWindowsPath 直接测试 Windows 路径判定与 Git Bash 校验，不改写全局 os.name。
    original_os_name = os.name
    _SHELL_CACHE.clear()
    try:
        # 1. 纯路径判定：System32 / SysWOW64 / WindowsApps（含解析后目标落入这些目录）均判为 WSL 启动器。
        assert _is_wsl_launcher_path(r"C:\Windows\System32\bash.EXE")
        assert _is_wsl_launcher_path(r"C:\Windows\SysWOW64\bash.exe")
        assert _is_wsl_launcher_path(r"C:\Users\Admin\AppData\Local\Microsoft\WindowsApps\bash.exe")
        assert _is_wsl_launcher_path(r"C:\Tools\alias\bash.exe", r"C:\Windows\System32\bash.exe")
        assert not _is_wsl_launcher_path(
            r"C:\Program Files\Git\usr\bin\bash.exe",
            r"C:\Program Files\Git\usr\bin\bash.exe",
        )

        # 2. 命中 WSL 启动器（System32 / WindowsApps）时必须立即拒绝且不得拉起 subprocess.run。
        def _forbid_run(*_args, **_kwargs):
            raise AssertionError("命中 WSL 启动器时不得调用 subprocess.run 拉起 WSL")

        monkeypatch.setattr(subprocess, "run", _forbid_run)
        for wsl_path in (
            r"C:\Windows\System32\bash.EXE",
            r"C:\Users\Admin\AppData\Local\Microsoft\WindowsApps\bash.exe",
        ):
            _SHELL_CACHE.clear()
            with pytest.raises(AssertionError) as wsl_exc:
                _validate_windows_shell("bash", wsl_path, wsl_path)
            assert "WSL" in str(wsl_exc.value)
            assert "usr\\bin" in str(wsl_exc.value)
            assert "PATH" in str(wsl_exc.value)

        # 3. 命中的可执行文件 uname -s 为 Linux（非 MSYS/MINGW）或退出码非零时必须明确拒绝。
        for proc in (
            subprocess.CompletedProcess(args=[], returncode=0, stdout="Linux\n", stderr=""),
            subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="failed"),
        ):
            _SHELL_CACHE.clear()
            monkeypatch.setattr(subprocess, "run", lambda *_args, p=proc, **_kwargs: p)
            with pytest.raises(AssertionError) as non_git_exc:
                _validate_windows_shell(
                    "bash", r"C:\Tools\other-bash.exe", r"C:\Tools\other-bash.exe"
                )
            assert "MSYS" in str(non_git_exc.value) or "MINGW" in str(non_git_exc.value)
            assert "usr\\bin" in str(non_git_exc.value)
            assert "PATH" in str(non_git_exc.value)

        # 4. 缺少 shell 时报错必须提示将 Git Bash usr\bin 放到 PATH 最前面。
        _SHELL_CACHE.clear()
        with pytest.raises(AssertionError) as missing_exc:
            _validate_windows_shell("sh", None)
        assert "usr\\bin" in str(missing_exc.value)
        assert "PATH" in str(missing_exc.value)

        # 5. uname -s 返回 MINGW64/MSYS 时放行并返回可执行路径。
        _SHELL_CACHE.clear()
        git_bash = r"C:\Program Files\Git\usr\bin\bash.exe"
        monkeypatch.setattr(
            subprocess,
            "run",
            lambda *_args, **_kwargs: subprocess.CompletedProcess(
                args=[], returncode=0, stdout="MINGW64_NT-10.0-19044\n", stderr=""
            ),
        )
        assert _validate_windows_shell("bash", git_bash, git_bash) == git_bash
        assert os.name == original_os_name
    finally:
        _SHELL_CACHE.clear()


def _extract_awk_regex_literals(script_text: str) -> list[str]:
    """从 shell 脚本嵌入的 awk 正则运算符（~ / !~ / sub(）中提取全部 /.../ 正则字面量。"""
    patterns: list[str] = []
    regex_call = re.compile(r"(?:!?~\s*|sub\(\s*|gsub\(\s*)/((?:\\.|[^/\n])+)/")
    for line in script_text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue
        for match in regex_call.finditer(line):
            patterns.append(match.group(1))
    return patterns


def test_awk_scripts_are_portable_posix_ere_for_busybox(tmp_path):
    sh_exe = _require_shell("sh")
    awk_exe = shutil.which("awk")
    grep_exe = shutil.which("grep")
    assert awk_exe is not None and grep_exe is not None

    gnu_only_tokens = (
        "IGNORECASE",
        "gensub(",
        "patsplit(",
        "asort(",
        "asorti(",
        "strftime(",
        "systime(",
        "mktime(",
        '"/dev/stderr"',
        '"/dev/stdout"',
    )
    bracket_pattern = re.compile(r"\[[^\]]*\]")
    non_posix_bracket_escapes = (
        r"\[",
        r"\]",
        r"\\",
        r"\/",
        r"\-",
        r"\s",
        r"\S",
        r"\d",
        r"\D",
        r"\w",
        r"\W",
    )
    pcre_shorthands = (r"\s", r"\S", r"\d", r"\D", r"\w", r"\W")

    for script in (HTTPS_ORIGIN_SCRIPT, HTTPS_HEALTHCHECK_SCRIPT):
        text = script.read_text(encoding="utf-8")
        for token in gnu_only_tokens:
            assert token not in text, (script.name, token)
        assert re.search(r"\bmatch\s*\([^,]+,[^,]+,", text) is None, (script.name, "3-arg match")
        # 多字符 split 分隔符会被当作 ERE 编译，不得含正则元字符。
        for split_fs in re.findall(r'\bsplit\([^,]+,[^,]+,\s*"([^"]*)"\)', text):
            if len(split_fs) > 1:
                assert not any(ch in split_fs for ch in r"^$.*+?()[]{}|\\"), (
                    script.name,
                    split_fs,
                )

        regex_literals = _extract_awk_regex_literals(text)
        assert regex_literals, script.name
        for literal in regex_literals:
            for shorthand in pcre_shorthands:
                assert shorthand not in literal, (script.name, literal, shorthand)
            # 禁止在字符类 [...] 中使用在 POSIX ERE / musl regcomp 下无效的反斜杠转义（如 \[ \] \\ \/ \-）。
            for non_posix in non_posix_bracket_escapes:
                if non_posix in literal:
                    for bracket in bracket_pattern.findall(literal):
                        assert non_posix not in bracket, (script.name, literal, non_posix)
                    # 同时拦截因为 \] 提前闭合导致 \[ 留在前一个方括号内的情况。
                    assert r"\]" not in literal, (script.name, literal)

            ere = (
                literal.replace(r"\/", "/")
                .replace(r"\t", "\t")
                .replace(r"\r", "\r")
                .replace(r"\n", "\n")
            )
            compiled = subprocess.run(
                [grep_exe, "-E", "-e", ere],
                input="probe\n",
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            assert compiled.returncode in (0, 1), (script.name, ere, compiled.stderr)

    # 在严格 --posix 模式下执行 https-origin.sh，核验所有典型正反例（含非 ASCII IDN 提示 Punycode）。
    posix_bin = tmp_path / "posix-bin"
    posix_bin.mkdir()
    _write_executable(
        posix_bin / "awk",
        f"""#!/bin/sh
exec "{_to_posix_path(Path(awk_exe))}" --posix "$@"
""",
    )
    posix_env = {
        **os.environ,
        "PATH": f"{posix_bin}{os.pathsep}{os.environ['PATH']}",
        "NATIVE_HSTS_MAX_AGE": "15552000",
    }
    script_posix = _to_posix_path(HTTPS_ORIGIN_SCRIPT)
    for raw_origin, expected_origin, expected_host in (
        ("https://admin.example.com", "https://admin.example.com", "admin.example.com"),
        ("HTTPS://Admin.Example.Com:443/", "https://admin.example.com", "admin.example.com"),
        ("https://[::1]:18443", "https://[::1]:18443", "[::1]"),
        ("https://[0:0:0:0:0:0:0:1]:443", "https://[::1]", "[::1]"),
        ("https://127.0.0.1:18443", "https://127.0.0.1:18443", "127.0.0.1"),
        (
            "https://xn--fiq228c.example.com:18443",
            "https://xn--fiq228c.example.com:18443",
            "xn--fiq228c.example.com",
        ),
    ):
        res = subprocess.run(
            [
                sh_exe,
                "-c",
                f'. "{script_posix}" && resolve_https_origin && printf "%s\\n%s\\n" "$NATIVE_PUBLIC_ORIGIN" "$NATIVE_SERVER_NAME"',
            ],
            env={**posix_env, "NATIVE_PUBLIC_ORIGIN": raw_origin},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        assert res.returncode == 0, (raw_origin, res.stderr)
        assert res.stdout.splitlines() == [expected_origin, expected_host]

    idn_res = subprocess.run(
        [sh_exe, "-c", f'. "{script_posix}" && resolve_https_origin'],
        env={**posix_env, "NATIVE_PUBLIC_ORIGIN": "https://中文.example.com"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert idn_res.returncode != 0
    assert "Punycode" in idn_res.stderr or "xn--" in idn_res.stderr


def test_mysql_ready_marker_and_healthcheck_verify_all_modules(tmp_path):
    mysql_compose = yaml.safe_load(MYSQL_COMPOSE.read_text("utf-8"))
    health_cmd = " ".join(mysql_compose["services"]["mysql"]["healthcheck"]["test"])
    for table in (
        "system_users",
        "infra_file_config",
        "member_config",
        "crm_customer",
        "im_config",
        "im_conversation",
        "im_service_session",
        "im_service_event",
        "im_reception",
        "im_agent_state",
        "pay_app",
        "product_sku",
        "trade_order",
        "trade_order_log",
        "trade_refund",
        "ai_provider",
        "ai_tool_policy",
        "ai_model",
        "ai_conversation",
        "ai_message",
        "ai_usage",
        "ai_action",
    ):
        assert table in health_cmd, table

    sh_exe = _require_shell("sh")
    marker_path = tmp_path / ".native-initialized"
    script_copy = tmp_path / "mark-ready.sh"
    script_text = MYSQL_MARK_READY.read_text(encoding="utf-8")
    # 官方 mysql:8.4 入口在执行 docker-entrypoint-initdb.d 前已经 file_env 展开 MYSQL_PASSWORD 并 unset MYSQL_PASSWORD_FILE。
    assert "MYSQL_PASSWORD_FILE" not in script_text
    assert "MYSQL_PASSWORD" in script_text
    assert "system_users" in script_text
    assert "infra_file_config" in script_text
    assert "member_config" in script_text
    assert ">= 109" in script_text
    for item in (
        "trade_order",
        "trade_order_log",
        "trade_refund",
        "trade.auto_receive_days",
        "trade.self_refund_days",
        "trade.order.reconcile",
        "trade.order.receive",
        "app_code = 'TRADE' AND status = 0",
        "10000000800203",
        "ai_tool_policy",
        "grants_json = '[]'",
        "10000000900402",
        "10900000011503",
    ):
        assert item in script_text
    # 复用七库测试的 INSERT 解析器，按配置键同时核对编号和初值。
    parse_rows = runpy.run_path(str(ROOT / "dushan-test/server/unit/test_sql_dialect_seeds.py"))[
        "_parse_insert_rows"
    ]
    seed = (ROOT / "dushan-backend/sql/mysql/ai/01_ai_data.sql").read_text(encoding="utf-8")
    rows = parse_rows(seed, "infra_config_data")
    for key in ("ai.enabled", "ai.mode"):
        (row,) = (item for item in rows if item["key"] == key)
        expected = f"FROM infra_config_data WHERE id = {row['id']} AND value = '{row['value']}'"
        assert expected in script_text, key
    assert "crm_receivable" in script_text
    assert "10000000300112" in script_text
    for table in ("im_conversation", "im_participant", "im_message"):
        assert table in script_text
    assert "10500000020001" in script_text
    for menu_id in (
        "10000000400001",
        "10000000400101",
        "10000000400102",
        "10000000400201",
        "10000000400202",
        "10000000400301",
        "10000000400302",
        "10000000400303",
    ):
        assert menu_id in script_text
    script_copy.write_text(
        script_text.replace("/var/lib/mysql/.native-initialized", _to_posix_path(marker_path)),
        encoding="utf-8",
        newline="\n",
    )

    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    _write_executable(
        stub_bin / "mysql",
        """#!/bin/sh
set -eu
if [ "${MYSQL_PWD:-}" != "${EXPECTED_MYSQL_PWD:-}" ]; then
    echo "unexpected MYSQL_PWD" >&2
    exit 2
fi
if [ "${STUB_MYSQL_EXIT:-0}" != "0" ]; then
    echo "ERROR 1146 (42S02): Table 'dushan_native.member_config' doesn't exist" >&2
    exit "$STUB_MYSQL_EXIT"
fi
printf '%s\\n' "$STUB_MYSQL_RESULT"
""",
    )
    base_env = {k: v for k, v in os.environ.items() if k != "MYSQL_PASSWORD_FILE"}
    base_env.update(
        {
            "PATH": f"{stub_bin}{os.pathsep}{os.environ['PATH']}",
            "MYSQL_USER": "dushan",
            "MYSQL_DATABASE": "dushan_native",
            "MYSQL_PASSWORD": "Aa9!testpassword1234",
            "EXPECTED_MYSQL_PWD": "Aa9!testpassword1234",
            "STUB_MYSQL_EXIT": "0",
        }
    )

    # 1. 缺少 MYSQL_PASSWORD 时必须立即报明确错误且不写就绪标记。
    missing_pwd_env = {k: v for k, v in base_env.items() if k != "MYSQL_PASSWORD"}
    missing_pwd = subprocess.run(
        [sh_exe, _to_posix_path(script_copy)],
        env=missing_pwd_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert missing_pwd.returncode != 0
    assert "MYSQL_PASSWORD" in missing_pwd.stderr
    assert not marker_path.exists()

    # 2. mysql 执行报错（如缺模块表返回非零退出码）时必须失败且不写就绪标记。
    sql_error = subprocess.run(
        [sh_exe, _to_posix_path(script_copy)],
        env={**base_env, "STUB_MYSQL_EXIT": "1", "STUB_MYSQL_RESULT": ""},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert sql_error.returncode != 0
    assert not marker_path.exists()

    # 3. 全量模块完整性校验不通过（返回 0）时必须失败且不写就绪标记。
    fail_run = subprocess.run(
        [sh_exe, _to_posix_path(script_copy)],
        env={**base_env, "STUB_MYSQL_RESULT": "0"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert fail_run.returncode != 0
    assert not marker_path.exists()

    # 4. 仅存在官方 entrypoint 导出的 MYSQL_PASSWORD（无 MYSQL_PASSWORD_FILE）且校验返回 1 时才写就绪标记。
    ok_run = subprocess.run(
        [sh_exe, _to_posix_path(script_copy)],
        env={**base_env, "STUB_MYSQL_RESULT": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert ok_run.returncode == 0, ok_run.stderr
    assert marker_path.exists()


def test_build_local_docker_image_only_builds_and_propagates_failure(tmp_path):
    frontend = ROOT / "dushan-frontend"
    package = json.loads((frontend / "package.json").read_text(encoding="utf-8"))
    command = package["scripts"]["build:docker"]
    assert command == "bash ./scripts/deploy/build-local-docker-image.sh"
    for language in ("", "en"):
        guide = frontend / "docs/src" / language / "guide/essentials/development.md"
        assert f'"build:docker": "{command}"' in guide.read_text(encoding="utf-8")
    argv = shlex.split(command)
    argv[0] = _require_shell(argv[0])
    script_text = FRONTEND_BUILD_SCRIPT.read_text(encoding="utf-8")
    assert b"\r\n" not in FRONTEND_BUILD_SCRIPT.read_bytes()
    assert "docker stop" not in script_text
    assert "docker rm" not in script_text
    assert "docker rmi" not in script_text

    # 将脚本复制到临时树中执行，避免对工作树产生任何副作用。
    fake_frontend = tmp_path / "dushan-frontend"
    deploy_dir = fake_frontend / "scripts/deploy"
    deploy_dir.mkdir(parents=True)
    script_copy = deploy_dir / "build-local-docker-image.sh"
    script_copy.write_bytes(FRONTEND_BUILD_SCRIPT.read_bytes())
    script_copy.chmod(0o644)
    (deploy_dir / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8", newline="\n")

    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    invocations_file = tmp_path / "docker-calls.log"
    _write_executable(
        stub_bin / "docker",
        f"""#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$*" >> "{_to_posix_path(invocations_file)}"
exit "${{STUB_DOCKER_EXIT:-0}}"
""",
    )
    base_env = {
        **os.environ,
        "PATH": f"{stub_bin}{os.pathsep}{os.environ['PATH']}",
    }

    # 1. 成功路径：仅调用 docker build，不停止/删除容器或旧镜像，不在源码目录写日志。
    ok = subprocess.run(
        argv,
        cwd=fake_frontend,
        env={**base_env, "STUB_DOCKER_EXIT": "0"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert ok.returncode == 0, ok.stderr
    calls = invocations_file.read_text(encoding="utf-8").splitlines()
    assert len(calls) == 1
    assert calls[0].startswith("build ")
    expected_repo_context = _to_posix_path(tmp_path)
    expected_dockerfile = _to_posix_path(deploy_dir / "Dockerfile")
    assert f"build {expected_repo_context} -f {expected_dockerfile} -t dushan-web" == calls[0]
    assert not (deploy_dir / "build-local-docker-image.log").exists()

    # 2. 失败路径：精确向上传播非零退出码，不静默吞错或报告成功。
    invocations_file.unlink()
    failed = subprocess.run(
        argv,
        cwd=fake_frontend,
        env={**base_env, "STUB_DOCKER_EXIT": "23"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert failed.returncode == 23
    assert "built successfully" not in failed.stdout
    calls = invocations_file.read_text(encoding="utf-8").splitlines()
    assert len(calls) == 1 and calls[0].startswith("build ")
    assert not (deploy_dir / "build-local-docker-image.log").exists()

    # 3. 显式传入空标签或多余参数时在调用 docker 前即失败。
    invocations_file.unlink()
    empty_tag = subprocess.run(
        [*argv, ""],
        cwd=fake_frontend,
        env={**base_env, "STUB_DOCKER_EXIT": "0"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert empty_tag.returncode != 0
    assert not invocations_file.exists()


def test_optional_vendor_db_compose_files_require_explicit_image():
    cases = (
        ("docker/db/dameng/compose.yaml", "dameng", "NATIVE_DAMENG_IMAGE"),
        ("docker/db/kingbase/compose.yaml", "kingbase", "NATIVE_KINGBASE_IMAGE"),
        ("docker/db/opengauss/compose.yaml", "opengauss", "NATIVE_OPENGAUSS_IMAGE"),
    )
    for relative_path, service_name, var_name in cases:
        compose = yaml.safe_load((ROOT / relative_path).read_text("utf-8"))
        image = compose["services"][service_name]["image"]
        assert image.startswith(f"${{{var_name}:?"), (relative_path, image)
        assert ":-" not in image, (relative_path, image)
        assert "sha256:" not in image, (relative_path, image)


def test_ftp_entrypoint_distinguishes_missing_shell_entry_from_read_error(tmp_path):
    sh_exe = _require_shell("sh")
    assert b"\r\n" not in FTP_ENTRYPOINT.read_bytes()

    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    vsftpd_log = tmp_path / "vsftpd.log"
    for cmd_name in ("id", "useradd", "chpasswd", "chown"):
        _write_executable(stub_bin / cmd_name, "#!/bin/sh\nexit 0\n")
    fake_vsftpd = _write_executable(
        stub_bin / "fake-vsftpd",
        f"""#!/bin/sh
printf '%s\\n' "$*" > "{_to_posix_path(vsftpd_log)}"
exit 0
""",
    )
    fake_home_base = tmp_path / "vsftpd-home"
    fake_shells = tmp_path / "shells"

    entrypoint_copy = tmp_path / "entrypoint.sh"
    entrypoint_copy.write_text(
        FTP_ENTRYPOINT.read_text(encoding="utf-8")
        .replace("/home/vsftpd", _to_posix_path(fake_home_base))
        .replace("/etc/shells", _to_posix_path(fake_shells))
        .replace("/usr/sbin/vsftpd", _to_posix_path(fake_vsftpd)),
        encoding="utf-8",
        newline="\n",
    )
    base_env = {
        **os.environ,
        "PATH": f"{stub_bin}{os.pathsep}{os.environ['PATH']}",
        "FTP_USER": "dushan",
        "FTP_PASS": "Aa9!ftppassword1234",
        "FTP_PASV_ADDRESS": "127.0.0.1",
    }

    # 1. /etc/shells 不存在（真实 grep 返回退出码 2）：必须原样退出非零并保留错误，不得创建文件或启动 vsftpd。
    read_error = subprocess.run(
        [sh_exe, _to_posix_path(entrypoint_copy)],
        env=base_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert read_error.returncode == 2
    assert read_error.stderr.strip() != ""
    assert not fake_shells.exists()
    assert not vsftpd_log.exists()

    # 2. /etc/shells 可读但未包含 /usr/sbin/nologin（grep 返回 1）：仅追加一次并启动 vsftpd。
    fake_shells.write_text("/bin/sh\n", encoding="utf-8", newline="\n")
    appended = subprocess.run(
        [sh_exe, _to_posix_path(entrypoint_copy)],
        env=base_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert appended.returncode == 0, appended.stderr
    assert fake_shells.read_text(encoding="utf-8").splitlines() == ["/bin/sh", "/usr/sbin/nologin"]
    assert vsftpd_log.exists()

    # 3. /etc/shells 已包含 /usr/sbin/nologin（grep 返回 0）：不重复追加并正常启动 vsftpd。
    vsftpd_log.unlink()
    already_present = subprocess.run(
        [sh_exe, _to_posix_path(entrypoint_copy)],
        env=base_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert already_present.returncode == 0, already_present.stderr
    assert fake_shells.read_text(encoding="utf-8").splitlines() == ["/bin/sh", "/usr/sbin/nologin"]
    assert vsftpd_log.exists()


def test_turbo_build_env_includes_frontend_compose_build_args():
    compose = yaml.safe_load(COMPOSE.read_text("utf-8"))
    args = compose["services"]["frontend"]["build"]["args"]
    turbo = json.loads((ROOT / "dushan-frontend/turbo.json").read_text("utf-8"))
    assert set(args) <= set(turbo["tasks"]["build"]["env"])


def test_compose_qr_login_origin_does_not_default_to_localhost():
    compose = yaml.safe_load(COMPOSE.read_text("utf-8"))
    qr_origin = compose["services"]["frontend"]["build"]["args"]["VITE_APP_QR_LOGIN_ORIGIN"]
    assert qr_origin == "${NATIVE_PUBLIC_ORIGIN:-}"
    assert "localhost" not in qr_origin


def _compile_dockerignore_rule(pattern: str) -> re.Pattern[str]:
    """将 Docker/BuildKit .dockerignore 模式编译为等价正则（支持 **、*、?）。"""
    normalized = pattern.strip().lstrip("/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    normalized = normalized.rstrip("/")
    regex_parts: list[str] = ["^"]
    index = 0
    length = len(normalized)
    while index < length:
        if normalized.startswith("**/", index):
            regex_parts.append("(?:.*/)?")
            index += 3
        elif normalized.startswith("/**", index):
            regex_parts.append("(?:/.*)?")
            index += 3
        elif normalized.startswith("**", index):
            regex_parts.append(".*")
            index += 2
        elif normalized[index] == "*":
            regex_parts.append("[^/]*")
            index += 1
        elif normalized[index] == "?":
            regex_parts.append("[^/]")
            index += 1
        else:
            regex_parts.append(re.escape(normalized[index]))
            index += 1
    regex_parts.append("$")
    return re.compile("".join(regex_parts))


def _parse_dockerignore(ignore_file: Path) -> list[tuple[bool, re.Pattern[str]]]:
    rules: list[tuple[bool, re.Pattern[str]]] = []
    for raw_line in ignore_file.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        is_exception = stripped.startswith("!")
        pattern = stripped[1:].strip() if is_exception else stripped
        if not pattern:
            continue
        rules.append((is_exception, _compile_dockerignore_rule(pattern)))
    return rules


def _dockerignore_includes(rules: list[tuple[bool, re.Pattern[str]]], rel_posix_path: str) -> bool:
    """按 Docker patternmatcher 语义（最后命中规则生效，覆盖当前路径及全部祖先目录）判定是否包含。"""
    clean = rel_posix_path.strip("/")
    segments = clean.split("/")
    prefixes = ["/".join(segments[: end + 1]) for end in range(len(segments))]
    excluded = False
    for is_exception, compiled in rules:
        if any(compiled.match(prefix) for prefix in prefixes):
            excluded = not is_exception
    return not excluded


def test_frontend_docker_build_context_ignore_and_license_layout_are_consistent():
    assert FRONTEND_DOCKERFILE.is_file()
    assert FRONTEND_DOCKERIGNORE.is_file()
    assert b"\r\n" not in FRONTEND_DOCKERFILE.read_bytes()
    assert b"\r\n" not in FRONTEND_DOCKERIGNORE.read_bytes()

    # 1. Compose 与本地构建脚本统一以仓库根为构建上下文，指向同一 Dockerfile 与专用忽略文件。
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    frontend_build = compose["services"]["frontend"]["build"]
    compose_context = (COMPOSE.parent / frontend_build["context"]).resolve()
    compose_dockerfile = (compose_context / frontend_build["dockerfile"]).resolve()
    assert compose_context == ROOT.resolve()
    assert compose_dockerfile == FRONTEND_DOCKERFILE.resolve()
    assert (compose_dockerfile.parent / f"{compose_dockerfile.name}.dockerignore").resolve() == (
        FRONTEND_DOCKERIGNORE.resolve()
    )

    build_script_text = FRONTEND_BUILD_SCRIPT.read_text(encoding="utf-8")
    assert 'REPO_ROOT=$(cd -- "${SCRIPT_DIR}/../../.." && pwd)' in build_script_text
    assert 'docker build "${REPO_ROOT}" -f "${SCRIPT_DIR}/Dockerfile"' in build_script_text

    # 2. Dockerfile 将前端置于 /app/dushan-frontend，两份根许可置于其父目录 /app/，
    #    最终静态目录必须校验 LICENSE 与 THIRD_PARTY_LICENSES.txt 均存在且非空。
    dockerfile_text = FRONTEND_DOCKERFILE.read_text(encoding="utf-8")
    assert "WORKDIR /app/dushan-frontend" in dockerfile_text
    assert "COPY LICENSE THIRD-PARTY-NOTICES /app/" in dockerfile_text
    assert "COPY dushan-frontend /app/dushan-frontend" in dockerfile_text
    assert "RUN pnpm run build:ele --concurrency=1" in dockerfile_text.splitlines()
    assert (
        "COPY --from=builder /app/dushan-frontend/apps/web-ele/dist /usr/share/nginx/html"
        in dockerfile_text
    )
    assert "COPY --from=builder /app/LICENSE /usr/share/nginx/html/LICENSE" in dockerfile_text
    assert "test -f /usr/share/nginx/html/LICENSE" in dockerfile_text
    assert "test -s /usr/share/nginx/html/LICENSE" in dockerfile_text
    assert "test -f /usr/share/nginx/html/THIRD_PARTY_LICENSES.txt" in dockerfile_text
    assert "test -s /usr/share/nginx/html/THIRD_PARTY_LICENSES.txt" in dockerfile_text
    assert (
        "COPY --from=builder --chmod=755 /app/dushan-frontend/scripts/deploy/05-require-api-upstream.sh /docker-entrypoint.d/05-require-api-upstream.sh"
        in dockerfile_text
    )
    assert (
        "COPY --from=builder /app/dushan-frontend/scripts/deploy/default.conf.template /etc/nginx/templates/default.conf.template"
        in dockerfile_text
    )

    # 3. 静态推算 Dockerfile.dockerignore 的包含与排除集合。
    rules = _parse_dockerignore(FRONTEND_DOCKERIGNORE)
    manifest = "dushan-frontend/internal/vite-config/src/plugins/approved-licenses.json"
    approved = json.loads((ROOT / manifest).read_text(encoding="utf-8"))
    assert isinstance(approved, dict) and approved
    expected_included = (
        "LICENSE",
        "THIRD-PARTY-NOTICES",
        "dushan-frontend/package.json",
        "dushan-frontend/pnpm-lock.yaml",
        "dushan-frontend/pnpm-workspace.yaml",
        "dushan-frontend/apps/web-ele/package.json",
        "dushan-frontend/apps/web-ele/index.html",
        "dushan-frontend/apps/web-ele/src/main.ts",
        "dushan-frontend/apps/web-ele/src/locales/langs/zh-CN/common.json",
        "dushan-frontend/apps/web-ele/public/favicon.ico",
        "dushan-frontend/packages/locales/src/langs/en-US/ui.json",
        "dushan-frontend/packages/@core/base/design/src/index.ts",
        "dushan-frontend/scripts/vsh/tsdown.config.ts",
        "dushan-frontend/internal/tsconfig/web-app.json",
        "dushan-frontend/internal/node-utils/tsconfig.build.json",
        "dushan-frontend/internal/node-utils/scripts/build.mjs",
        "dushan-frontend/internal/vite-config/src/plugins/inject-app-loading/default-loading.html",
        "dushan-frontend/apps/web-ele/.env",
        "dushan-frontend/apps/web-ele/.env.production",
        "dushan-frontend/internal/vite-config/src/plugins/license.ts",
        manifest,
        "dushan-frontend/scripts/deploy/Dockerfile",
        "dushan-frontend/scripts/deploy/05-require-api-upstream.sh",
        "dushan-frontend/scripts/deploy/default.conf.template",
    )
    for rel_path in expected_included:
        assert _dockerignore_includes(rules, rel_path), f"构建上下文缺少必需输入：{rel_path}"

    expected_excluded = (
        ".env",
        ".env.local",
        ".env.production",
        "dushan-frontend/.env",
        "dushan-frontend/.env.local",
        "dushan-frontend/apps/web-ele/.env.local",
        "dushan-frontend/apps/web-ele/.env.production.local",
        "dushan-frontend/apps/web-ele/.env.development",
        "dushan-frontend/apps/backend-mock/.env",
        "dushan-frontend/node_modules/vue/index.js",
        "dushan-frontend/apps/web-ele/node_modules/element-plus/index.js",
        "dushan-frontend/apps/web-ele/dist/index.html",
        "dushan-frontend/apps/web-ele/dist.zip",
        "dushan-frontend/.turbo/cache/entry",
        "dushan-frontend/.cache/data",
        ".git/HEAD",
        "dushan-frontend/.git/config",
        "Temp/docker-runtime/credentials.json",
        "dushan-frontend/Temp/npm/cache",
        "dushan-backend/application.yaml",
        "docker/prepare.py",
        "dushan-deskbase/package.json",
        ".idea/workspace.xml",
        "dushan-frontend/.vscode/settings.json",
        "dushan-frontend/.claude/settings.json",
        "dushan-frontend/scripts/deploy/build-local-docker-image.log",
        "dushan-frontend/cert.pem",
        "dushan-frontend/secrets.json",
        "dushan-frontend/credentials.json",
        "dushan-frontend/.npmrc",
        "dushan-frontend/apps/web-ele/src/secrets.json",
        "dushan-frontend/packages/locales/src/langs/en-US/credentials.json",
        "dushan-frontend/apps/web-ele/.npmrc",
        "dushan-frontend/packages/example/.npmrc",
        "dushan-frontend/internal/config/.netrc",
        "dushan-frontend/internal/vite-config/src/plugins/other.json",
        "dushan-frontend/internal/vite-config/src/plugins/.approved-licenses.json",
        "dushan-frontend/internal/vite-config/src/approved-licenses.json",
        "dushan-frontend/apps/web-ele/public/private.json",
        "dushan-frontend/packages/example/.ssh/config",
        "dushan-frontend/packages/example/.aws/credentials",
        "dushan-frontend/apps/web-ele/.git/config",
        "dushan-frontend/scripts/deploy/local.yml",
        "dushan-frontend/Temp/fixture.ts",
        "dushan-frontend/apps/web-ele/node_modules/example/src/index.ts",
        "dushan-frontend/internal/node-utils/node_modules/untrusted/package.json",
        "dushan-frontend/packages/example/Temp/index.ts",
        "dushan-frontend/packages/example/.cache/data.ts",
        "dushan-frontend/packages/example/dist/index.d.ts",
        "dushan-frontend/apps/web-ele/src/locales/langs/zh-CN/secrets.json",
    )
    for rel_path in expected_excluded:
        assert not _dockerignore_includes(rules, rel_path), (
            f"构建上下文意外放行敏感或无关路径：{rel_path}"
        )

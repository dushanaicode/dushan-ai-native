from __future__ import annotations

import configparser
import copy
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tomllib
from collections.abc import Mapping
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
GITLEAKS_CONFIG = ROOT / ".gitleaks.toml"
WORKFLOWS_DIR = ROOT / ".github" / "workflows"
CI_WORKFLOW = WORKFLOWS_DIR / "ci.yml"
SECRET_SCAN_WORKFLOW = WORKFLOWS_DIR / "secret-scan.yml"
GITEE_SYNC_WORKFLOW = WORKFLOWS_DIR / "gitee-sync.yml"

APPROVED_ACTIONS: dict[str, tuple[str, str]] = {
    "actions/checkout": ("3d3c42e5aac5ba805825da76410c181273ba90b1", "v7.0.1"),
    "actions/setup-python": ("6d4fd22b20465ccc0f7354476588e8df7c9ca0e0", "v7.1.0"),
    "actions/setup-node": ("949feb2413d6458794dcd2491c4babbbce0c15c1", "v7.1.0"),
    "pnpm/action-setup": ("73e46992e05b19abd31f2f3c20e0e7370d762115", "v6.1.1"),
    "dorny/paths-filter": ("ceb8a2b8f2d89434be7ff52d3de7ec3738c5cc9d", "v4.0.3"),
    "astral-sh/setup-uv": ("1db35dd8eee11c5894872e0b383ae6c406cf738d", "v10.4.0"),
}

GITLEAKS_URL = (
    "https://github.com/gitleaks/gitleaks/releases/download/"
    "v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz"
)
GITLEAKS_SHA256 = "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
GITEE_KNOWN_HOST = (
    "gitee.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEKxHSJ7084RmkJ4YdEi5tngynE8aZe2uEoVVsB/OvYN"
)
ZERO_SHA = "0" * 40
REPO_FULL_NAME = "dushanaicode/dushan-ai-native"
PR_FORBIDDEN_SECRETS_PATTERN = re.compile(r"\bsecrets\s*(\.|\[|\))")
APPROVED_LOCAL_REUSABLE_WORKFLOWS = frozenset({"./.github/workflows/secret-scan.yml"})
REQUIRED_CI_MIRROR_JOB_NAMES = ("CI Gate", "Secret scan / Gitleaks commit scan")

# 11 条误报，逐条锁定规则、完整路径和正则摘要。前六条只匹配取值，后五条只匹配整行。
APPROVED_GITLEAKS_ALLOWLISTS: tuple[tuple[str, str, str], ...] = (
    # Apple OAuth 使用的公开椭圆曲线类名。
    (
        "generic-api-key",
        r"^dushan-backend/framework/starter_auth/provider/apple_provider\.py$",
        "2a4d637319be9303ed6c2b116aa15144d1adb7039d302281d8c8e27b9391cb19",
    ),
    # 在线设备 OpenAPI 响应中的 tokenId 占位符。
    (
        "generic-api-key",
        r"^dushan-backend/module_system/controller/admin/user/vo/profile/profile_online_device_vo\.py$",
        "78426eb31002d78caf3bc8a61e8c1b732360c4f49feeca9889c1af2fdd8df79a",
    ),
    # 短信日志 OpenAPI 示例中的请求 UUID。
    (
        "generic-api-key",
        r"^dushan-backend/module_system/controller/admin/sms/vo/log/sms_log_resp_vo\.py$",
        "d1c092f14c0a45b7338d02fd6e5567362e960c88182542ba91b31b7db9576f86",
    ),
    # 用于验证拒绝无签名令牌的 JWT 反例。
    (
        "jwt",
        r"^dushan-test/framework/starter_security/test_authentication\.py$",
        "e8fb8794725c229da0771602aff223b587d6a663614e1b95d009aa66ad3ba7c2",
    ),
    # 用于验证脱敏结果的合成十六进制字符串。
    (
        "generic-api-key",
        r"^dushan-test/framework/starter_web/test_upload_and_security\.py$",
        "fd50e066440006ac73c1aaa65acb9c25cacc7ba37a24d0c662db02c20daacc51",
    ),
    # 重置密码失败用例中故意提交的无效输入。
    (
        "generic-api-key",
        r"^dushan-test/tools/frontend-audit/public-auth-negative\.mjs$",
        "fb4feec168f25ae6e0b70d8bc42b9f7201ae34845054694e8f2859604d33a7b6",
    ),
    # RFC 6455 的公开握手示例，用于 WebSocket 探活，历史版本有两种缩进。
    (
        "generic-api-key",
        r"^docker/app/start\.sh$",
        "6d17ee15a842b17f2786efcc270519652cbbffa082ddc3da80963e103122bea5",
    ),
    # 支付演示订单合同中的固定幂等键样例，无认证能力。
    (
        "generic-api-key",
        r"^dushan-test/module_pay/contracts/admin\.json$",
        "0cb0f0cfe3e2296fb07817c3776af6ad7d1f978c7a87ea01fb1156e22fba1080",
    ),
    # 历史社交客户端缓存调用，token_loader 是回调函数名。
    (
        "generic-api-key",
        r"^dushan-backend/module_system/service/social/social_client_service_impl\.py$",
        "df4727795e7fa5e3d0f5dd51162882e266c32bb8d73fa062db5d55f108827dfa",
    ),
    # 工作流测试中的 RFC 6455 握手样本。
    (
        "generic-api-key",
        r"^dushan-test/deployment/test_github_workflows\.py$",
        "5d2c4842c483a14e40f58f2c15f7892b599edb29673f90abeae2ee766c8cc910",
    ),
    # 工作流测试中的历史社交客户端缓存调用样本。
    (
        "generic-api-key",
        r"^dushan-test/deployment/test_github_workflows\.py$",
        "3f451c5417e581bc53415c714dad8ac64df053e68636495352ed2f7527f5b56a",
    ),
)

_GITLEAKS_LINE_SAMPLES = {
    "docker/app/start.sh": (
        "        -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ=='"
    ),
    "dushan-test/module_pay/contracts/admin.json": '      "requestKey": "'
    + "1234567890ABCDEF" * 2
    + '",',
    "dushan-backend/module_system/service/social/social_client_service_impl.py": (
        "            SystemCacheKeyConstants.SOCIAL_CLIENT, cache_key, token_loader, ttl_seconds=7200"
    ),
}

_WSL_LAUNCHER_DIRS = frozenset({"system32", "syswow64", "windowsapps"})
_GIT_BASH_USR_BIN = Path(r"C:\Program Files\Git\usr\bin")
_GIT_MINGW_BIN = Path(r"C:\Program Files\Git\mingw64\bin")
_BASH_CACHE: str | None = None
_PWSH_CACHE: str | None = None


def _is_wsl_launcher(candidate: Path) -> bool:
    if os.name != "nt":
        return False
    resolved = candidate.resolve()
    parts = {part.lower() for part in candidate.parts} | {part.lower() for part in resolved.parts}
    return bool(_WSL_LAUNCHER_DIRS & parts)


def _find_shell_tool(name: str, *, verify_msys_uname: bool = False) -> str | None:
    """定位 POSIX 命令行工具；Windows 上跳过 WSL 启动器，必要时回退检查 Git Bash 目录。"""
    candidates: list[Path] = []
    if os.name == "nt":
        preferred = _GIT_BASH_USR_BIN / f"{name}.exe"
        if preferred.is_file():
            candidates.append(preferred)
    which_path = shutil.which(name)
    if which_path is not None:
        candidates.append(Path(which_path))

    for candidate in candidates:
        if _is_wsl_launcher(candidate):
            continue
        resolved = candidate.resolve()
        if verify_msys_uname and os.name == "nt":
            probe = subprocess.run(
                [str(resolved), "-c", "uname -s"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=10,
                check=False,
            )
            if probe.returncode == 0 and probe.stdout.strip().upper().startswith(("MSYS", "MINGW")):
                return str(resolved)
            continue
        return str(resolved)
    return None


def _preflight_required_tools() -> dict[str, str]:
    """统一预检部署测试依赖的外部工具，缺项时一次性列出缺失工具并失败。"""
    found: dict[str, str] = {}
    missing: list[str] = []

    ps_exe = shutil.which("pwsh")
    if ps_exe is None:
        ps_exe = shutil.which("powershell")
    if ps_exe is None:
        missing.append("pwsh/powershell")
    else:
        found["powershell"] = ps_exe

    git_exe = shutil.which("git")
    if git_exe is None:
        missing.append("git")
    else:
        found["git"] = git_exe

    bash_exe = _find_shell_tool("bash", verify_msys_uname=True)
    if bash_exe is None:
        missing.append("bash（Windows 需 Git Bash，禁止 WSL）" if os.name == "nt" else "bash")
    else:
        found["bash"] = bash_exe

    sh_exe = _find_shell_tool("sh", verify_msys_uname=True)
    if sh_exe is None:
        missing.append("sh（Windows 需 Git Bash，禁止 WSL）" if os.name == "nt" else "sh")
    else:
        found["sh"] = sh_exe

    grep_exe = _find_shell_tool("grep")
    if grep_exe is None:
        missing.append("grep")
    else:
        found["grep"] = grep_exe

    awk_exe = _find_shell_tool("awk")
    if awk_exe is None:
        missing.append("awk（需支持 --posix）")
    else:
        awk_probe = subprocess.run(
            [awk_exe, "--posix", "BEGIN { exit 0 }"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
            check=False,
        )
        if awk_probe.returncode != 0:
            missing.append(f"awk（当前 {awk_exe} 不支持 --posix，Linux 请安装 GNU gawk）")
        else:
            found["awk"] = awk_exe

    if missing:
        raise AssertionError("部署测试工具预检失败，缺少必需工具：" + "、".join(missing))
    return found


def _require_git_bash() -> str:
    """定位 Git Bash（Windows 上拒绝 WSL 启动器），供离线执行工作流内联脚本使用。"""
    global _BASH_CACHE
    if _BASH_CACHE is not None:
        return _BASH_CACHE

    bash_exe = _find_shell_tool("bash", verify_msys_uname=True)
    if bash_exe is not None:
        _BASH_CACHE = bash_exe
        return _BASH_CACHE

    raise AssertionError(
        "未找到可用的 bash（Windows 上需要 Git Bash C:\\Program Files\\Git\\usr\\bin\\bash.exe，禁止使用 WSL）"
    )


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


def _load_workflow(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    parsed = yaml.safe_load(raw)
    assert isinstance(parsed, dict), f"{path.name} 顶层必须为 YAML 映射"
    return parsed


def _workflow_triggers(parsed: dict[str, Any]) -> dict[str, Any]:
    # PyYAML 1.1 会将未加引号的键名 on 解析为布尔 True。
    if "on" in parsed:
        triggers = parsed["on"]
    elif True in parsed:
        triggers = parsed[True]
    else:
        raise AssertionError("工作流缺少 on 触发定义")
    assert isinstance(triggers, dict)
    return triggers


def _extract_step(workflow_path: Path, job_id: str, step_id: str) -> dict[str, Any]:
    workflow = _load_workflow(workflow_path)
    job = workflow["jobs"][job_id]
    for step in job["steps"]:
        if isinstance(step, dict) and "id" in step and step["id"] == step_id:
            return step
    raise AssertionError(f"未在 {workflow_path.name} 的 job={job_id} 中找到步骤 id={step_id}")


def _build_bash_env(
    *,
    host_env: Mapping[str, str],
    shim_dir: Path,
    extra_env: dict[str, str],
) -> dict[str, str]:
    """从宿主映射继承已有的用户目录变量，单独隔离临时目录和 Git 配置。"""
    shim_dir.mkdir(parents=True, exist_ok=True)
    temp_dir = (shim_dir.parent / "tmp").resolve()
    temp_dir.mkdir(parents=True, exist_ok=True)
    git_config_global = (shim_dir.parent / "gitconfig").resolve()
    if not git_config_global.exists():
        git_config_global.write_text("", encoding="utf-8", newline="\n")

    python_posix = _to_posix_path(Path(sys.executable))
    _write_executable(
        shim_dir / "python3",
        f'#!/usr/bin/env bash\nexec "{python_posix}" "$@"\n',
    )

    path_entries: list[str] = [_to_posix_path(shim_dir)]
    if os.name == "nt":
        for git_dir in (_GIT_MINGW_BIN, _GIT_BASH_USR_BIN):
            if git_dir.is_dir():
                path_entries.append(_to_posix_path(git_dir))
    else:
        path_entries.append(host_env["PATH"])

    temp_str = str(temp_dir)
    env: dict[str, str] = {
        "PATH": ":".join(path_entries),
        "TEMP": temp_str,
        "TMP": temp_str,
        "TMPDIR": temp_str,
        "GIT_CONFIG_GLOBAL": str(git_config_global),
        "GIT_CONFIG_NOSYSTEM": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "GIT_TERMINAL_PROMPT": "0",
    }
    for key in ("HOME", "USERPROFILE"):
        if key in host_env:
            env[key] = host_env[key]
    if os.name == "nt":
        for win_key in ("SYSTEMROOT", "WINDIR", "COMSPEC"):
            if win_key in host_env:
                env[win_key] = host_env[win_key]
    env.update(extra_env)
    return env


def _run_bash_script(
    script: str,
    *,
    cwd: Path,
    shim_dir: Path,
    extra_env: dict[str, str],
    timeout: int = 30,
) -> subprocess.CompletedProcess[str]:
    bash = _require_git_bash()
    shim_dir.parent.mkdir(parents=True, exist_ok=True)
    script_file = shim_dir.parent / "step-script.sh"
    script_file.write_text(script, encoding="utf-8", newline="\n")
    env = _build_bash_env(host_env=os.environ, shim_dir=shim_dir, extra_env=extra_env)
    return subprocess.run(
        [bash, _to_posix_path(script_file)],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )


def _git(cwd: Path, *args: str) -> str:
    git_config_global = (cwd.parent / ".test-gitconfig").resolve()
    if not git_config_global.exists():
        git_config_global.write_text("", encoding="utf-8", newline="\n")
    env = dict(os.environ)
    env["GIT_CEILING_DIRECTORIES"] = str(cwd.parent)
    env["GIT_CONFIG_GLOBAL"] = str(git_config_global)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed (exit={result.returncode}):\n"
            f"stdout={result.stdout}\nstderr={result.stderr}"
        )
    return result.stdout.strip()


def _init_work_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Workflow Test")
    _git(repo, "config", "user.email", "workflow-test@example.invalid")


def _commit_file(repo: Path, rel_path: str, content: str, message: str) -> str:
    target = repo / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8", newline="\n")
    _git(repo, "add", rel_path)
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _snapshot_bare_refs(bare_repo: Path) -> dict[str, str]:
    output = _git(bare_repo, "for-each-ref", "--format=%(refname) %(objectname)")
    refs: dict[str, str] = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        ref_name, sha = line.split(" ", 1)
        refs[ref_name] = sha
    return refs


def _make_ci_run_payload(
    *,
    head_sha: str,
    status: str = "completed",
    conclusion: str | None = "success",
    event: str = "push",
    head_branch: str = "main",
    path: str = ".github/workflows/ci.yml",
    name: str = "CI",
    repo_full_name: str = REPO_FULL_NAME,
    extra_runs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    runs: list[dict[str, Any]] = [
        {
            "id": 1001,
            "name": name,
            "path": path,
            "event": event,
            "head_branch": head_branch,
            "head_sha": head_sha,
            "status": status,
            "conclusion": conclusion,
            "head_repository": {"full_name": repo_full_name},
        }
    ]
    if extra_runs is not None:
        runs.extend(extra_runs)
    return {"total_count": len(runs), "workflow_runs": runs}


def _make_ci_jobs_payload(
    *,
    head_sha: str,
    run_id: int = 1001,
    gate_status: str = "completed",
    gate_conclusion: str | None = "success",
    secret_scan_status: str = "completed",
    secret_scan_conclusion: str | None = "success",
    include_gate: bool = True,
    include_secret_scan: bool = True,
    gate_head_sha: str | None = None,
    secret_scan_head_sha: str | None = None,
    extra_jobs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    jobs: list[dict[str, Any]] = []
    if include_gate:
        jobs.append(
            {
                "id": 2001,
                "run_id": run_id,
                "head_sha": head_sha if gate_head_sha is None else gate_head_sha,
                "status": gate_status,
                "conclusion": gate_conclusion,
                "name": "CI Gate",
            }
        )
    if include_secret_scan:
        jobs.append(
            {
                "id": 2002,
                "run_id": run_id,
                "head_sha": head_sha if secret_scan_head_sha is None else secret_scan_head_sha,
                "status": secret_scan_status,
                "conclusion": secret_scan_conclusion,
                "name": "Secret scan / Gitleaks commit scan",
            }
        )
    if extra_jobs is not None:
        jobs.extend(extra_jobs)
    return {"total_count": len(jobs), "jobs": jobs}


def _install_fake_curl_json(
    shim_dir: Path,
    payload: dict[str, Any],
    *,
    jobs_payload: dict[str, Any] | None = None,
    pre_hook_shell: str = "",
) -> Path:
    runs_response_file = shim_dir.parent / "curl-runs-response.json"
    runs_response_file.write_text(json.dumps(payload), encoding="utf-8", newline="\n")
    jobs_response_file = shim_dir.parent / "curl-jobs-response.json"
    if jobs_payload is not None:
        jobs_response_file.write_text(json.dumps(jobs_payload), encoding="utf-8", newline="\n")
    elif jobs_response_file.exists():
        jobs_response_file.unlink()
    log_file = shim_dir.parent / "curl-args.log"
    runs_posix = _to_posix_path(runs_response_file)
    jobs_posix = _to_posix_path(jobs_response_file)
    log_posix = _to_posix_path(log_file)
    _write_executable(
        shim_dir / "curl",
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        f'printf "%s\\n" "$*" >> "{log_posix}"\n'
        'url="${@: -1}"\n'
        'if [[ "$url" == *"/actions/workflows/ci.yml/runs"* ]]; then\n'
        f"{pre_hook_shell}\n"
        f'  cat "{runs_posix}"\n'
        'elif [[ "$url" == *"/actions/runs/"*"/jobs"* ]]; then\n'
        f'  if [[ ! -f "{jobs_posix}" ]]; then\n'
        '    echo "fake curl missing jobs response for $url" >&2\n'
        "    exit 1\n"
        "  fi\n"
        f'  cat "{jobs_posix}"\n'
        "else\n"
        '  echo "fake curl unexpected URL: $url" >&2\n'
        "  exit 1\n"
        "fi\n",
    )
    return log_file


def _base_gitee_sync_env(
    *,
    source_bare: Path,
    target_bare: Path,
    event_name: str,
    mirror_enabled: str = "true",
    ssh_key: str = "-----BEGIN OPENSSH PRIVATE KEY-----\ntest-key\n-----END OPENSSH PRIVATE KEY-----",
    overrides: dict[str, str] | None = None,
) -> dict[str, str]:
    env = {
        "GITHUB_TOKEN": "ghs_test_token",
        "GITHUB_API_URL": "https://api.github.invalid",
        "GITHUB_REPOSITORY": REPO_FULL_NAME,
        "GITHUB_EVENT_NAME": event_name,
        "GITHUB_REF": "",
        "GITHUB_SHA": "",
        "GITHUB_EVENT_AFTER": "",
        "GITHUB_EVENT_DELETED": "false",
        "WORKFLOW_RUN_ID": "",
        "WORKFLOW_RUN_NAME": "",
        "WORKFLOW_RUN_PATH": "",
        "WORKFLOW_RUN_STATUS": "",
        "WORKFLOW_RUN_CONCLUSION": "",
        "WORKFLOW_RUN_EVENT": "",
        "WORKFLOW_RUN_HEAD_BRANCH": "",
        "WORKFLOW_RUN_HEAD_SHA": "",
        "WORKFLOW_RUN_HEAD_REPO": "",
        "DISPATCH_REF": "",
        "GITEE_MIRROR_ENABLED": mirror_enabled,
        "GITEE_SSH_PRIVATE_KEY": ssh_key,
        "SOURCE_REMOTE_URL": _to_posix_path(source_bare),
        "TARGET_REMOTE_URL": _to_posix_path(target_bare),
    }
    if overrides is not None:
        env.update(overrides)
    return env


def _build_compliant_license_tree(root: Path) -> None:
    (root / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    (root / "THIRD-PARTY-NOTICES").write_text("Third-party notices\n", encoding="utf-8")

    root_pkg = root / "package.json"
    root_pkg.write_text(
        json.dumps({"name": "dushan-root", "license": "MIT"}),
        encoding="utf-8",
    )

    fe_pkg = root / "dushan-frontend" / "package.json"
    fe_pkg.parent.mkdir(parents=True, exist_ok=True)
    fe_pkg.write_text(
        json.dumps({"name": "dushan-frontend-monorepo", "license": "MIT"}),
        encoding="utf-8",
    )

    fe_app_pkg = root / "dushan-frontend" / "apps" / "web-ele" / "package.json"
    fe_app_pkg.parent.mkdir(parents=True, exist_ok=True)
    fe_app_pkg.write_text(
        json.dumps({"name": "@vben/web-ele", "license": "MIT"}),
        encoding="utf-8",
    )

    db_pkg = root / "dushan-deskbase" / "package.json"
    db_pkg.parent.mkdir(parents=True, exist_ok=True)
    db_pkg.write_text(
        json.dumps({"name": "dushan-deskbase", "license": "MIT"}),
        encoding="utf-8",
    )

    be_pyproject = root / "dushan-backend" / "pyproject.toml"
    be_pyproject.parent.mkdir(parents=True, exist_ok=True)
    be_pyproject.write_text(
        '[project]\nname = "dushan-backend"\nlicense = "MIT"\n',
        encoding="utf-8",
    )

    ws_cargo = root / "dushan-deskbase" / "Cargo.toml"
    ws_cargo.write_text(
        '[workspace]\nmembers = ["crates/framework"]\n\n'
        '[workspace.package]\nversion = "0.1.0"\nlicense = "MIT"\n',
        encoding="utf-8",
    )

    member_cargo = root / "dushan-deskbase" / "crates" / "framework" / "Cargo.toml"
    member_cargo.parent.mkdir(parents=True, exist_ok=True)
    member_cargo.write_text(
        '[package]\nname = "deskbase-framework"\nversion = "0.1.0"\nlicense.workspace = true\n',
        encoding="utf-8",
    )

    # vendor 目录下允许保留上游原始 MIT 声明。
    vendor_cargo = root / "dushan-deskbase" / "vendor" / "calamine" / "Cargo.toml"
    vendor_cargo.parent.mkdir(parents=True, exist_ok=True)
    vendor_cargo.write_text(
        '[package]\nname = "calamine"\nversion = "0.37.0"\nlicense = "MIT"\n',
        encoding="utf-8",
    )
    vendor_pkg = root / "dushan-deskbase" / "vendor" / "sample" / "package.json"
    vendor_pkg.parent.mkdir(parents=True, exist_ok=True)
    vendor_pkg.write_text(
        json.dumps({"name": "vendor-sample", "license": "MIT"}),
        encoding="utf-8",
    )


def _require_powershell() -> str:
    """定位可用的 PowerShell 可执行文件，供语法解析校验内联 pwsh 步骤使用。"""
    global _PWSH_CACHE
    if _PWSH_CACHE is not None:
        return _PWSH_CACHE
    tools = _preflight_required_tools()
    _PWSH_CACHE = tools["powershell"]
    return _PWSH_CACHE


def _check_pwsh_syntax(script_file: Path, *, parser_dir: Path) -> subprocess.CompletedProcess[str]:
    ps_exe = _require_powershell()
    parser_script = parser_dir / "parse-pwsh-syntax.ps1"
    parser_script.write_text(
        "param([string]$TargetPath)\n"
        "$ErrorActionPreference = 'Stop'\n"
        "$content = Get-Content -LiteralPath $TargetPath -Raw\n"
        "$tokens = $null\n"
        "$errors = $null\n"
        "[void][System.Management.Automation.Language.Parser]::ParseInput(\n"
        "    $content, [ref]$tokens, [ref]$errors\n"
        ")\n"
        "if ($null -ne $errors -and $errors.Count -gt 0) {\n"
        "    foreach ($err in $errors) {\n"
        "        [Console]::Error.WriteLine($err.Message)\n"
        "    }\n"
        "    exit 1\n"
        "}\n",
        encoding="utf-8",
        newline="\n",
    )
    return subprocess.run(
        [ps_exe, "-NoProfile", "-NonInteractive", "-File", str(parser_script), str(script_file)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        check=False,
    )


def _assert_no_secret_references(raw: str, *, label: str) -> None:
    match = PR_FORBIDDEN_SECRETS_PATTERN.search(raw)
    assert match is None, f"{label} 不得引用任何 secret（命中：{match.group(0)!r}）"


def test_workflows_exist_valid_yaml_and_forbid_pull_request_target():
    workflow_files = sorted(
        path
        for path in WORKFLOWS_DIR.iterdir()
        if path.is_file() and path.suffix.lower() in {".yml", ".yaml"}
    )
    assert workflow_files == [CI_WORKFLOW, GITEE_SYNC_WORKFLOW, SECRET_SCAN_WORKFLOW]

    for wf_path in workflow_files:
        raw = wf_path.read_text(encoding="utf-8")
        assert "pull_request_target" not in raw, f"{wf_path.name} 不得使用 pull_request_target"
        parsed = _load_workflow(wf_path)
        triggers = _workflow_triggers(parsed)
        assert "pull_request_target" not in triggers


def test_deployment_tool_preflight_passes_and_reports_each_missing_tool(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    tools = _preflight_required_tools()
    assert set(tools) == {"powershell", "git", "bash", "sh", "grep", "awk"}

    real_which = shutil.which
    real_run = subprocess.run
    empty_git_usr = tmp_path / "no-git-usr"
    empty_git_usr.mkdir()

    # 逐项模拟缺少 pwsh/powershell、git、bash、sh、grep、awk，必须报出对应工具名并直接失败。
    for missing_names, expected_label in (
        ({"pwsh", "powershell"}, "pwsh/powershell"),
        ({"git"}, "git"),
        ({"bash"}, "bash"),
        ({"sh"}, "sh"),
        ({"grep"}, "grep"),
        ({"awk"}, "awk"),
    ):
        monkeypatch.setattr(sys.modules[__name__], "_GIT_BASH_USR_BIN", empty_git_usr)
        monkeypatch.setattr(
            shutil,
            "which",
            lambda name, _blocked=missing_names: None if name in _blocked else real_which(name),
        )
        with pytest.raises(AssertionError, match=re.escape(expected_label)):
            _preflight_required_tools()
        if "awk" in missing_names:
            with pytest.raises(AssertionError, match="--posix"):
                _preflight_required_tools()

    # 模拟存在不支持 --posix 的 awk（如未装 gawk 的 mawk），必须报出 awk 与 --posix 并失败。
    monkeypatch.undo()

    def _fake_run(cmd: Any, *args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if isinstance(cmd, list) and len(cmd) >= 2 and cmd[1] == "--posix":
            return subprocess.CompletedProcess(cmd, 2, "", "awk: unknown option --posix\n")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", _fake_run)
    with pytest.raises(AssertionError, match=r"awk.*--posix"):
        _preflight_required_tools()


@pytest.mark.parametrize(
    "home_vars",
    [{}, {"HOME": "home"}, {"USERPROFILE": "profile"}, {"HOME": "home", "USERPROFILE": "profile"}],
)
def test_bash_subenv_preserves_home_and_isolates_temp_and_git_config(
    tmp_path: Path, home_vars: dict[str, str]
):
    # 模拟的宿主变量只用于构造映射，不传给真实进程。
    host_env = {"PATH": "host-bin", **home_vars}
    env = _build_bash_env(host_env=host_env, shim_dir=tmp_path / "bin", extra_env={})

    assert {key: env[key] for key in ("HOME", "USERPROFILE") if key in env} == home_vars
    assert host_env == {"PATH": "host-bin", **home_vars}
    assert env["TEMP"] == env["TMP"] == env["TMPDIR"] == str((tmp_path / "tmp").resolve())
    assert env["GIT_CONFIG_GLOBAL"] == str((tmp_path / "gitconfig").resolve())
    assert Path(env["GIT_CONFIG_GLOBAL"]).is_file()
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"


def test_bash_process_uses_temporary_git_config_and_temp_directory(tmp_path: Path):
    (tmp_path / "gitconfig").write_text(
        "[isolationcheck]\n\tsource = test-only\n", encoding="utf-8", newline="\n"
    )
    probe = _run_bash_script(
        "set -eu\n"
        'printf "CONFIG=%s\\n" "$(git config --global --get isolationcheck.source)"\n'
        'printf "NOSYSTEM=%s\\n" "$GIT_CONFIG_NOSYSTEM"\n'
        'printf "MKTEMP=%s\\n" "$(mktemp)"\n'
        "python3 -c \"import tempfile; print('PYTEMP=' + tempfile.gettempdir())\"\n",
        cwd=tmp_path,
        shim_dir=tmp_path / "bin",
        extra_env={},
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr
    lines = dict(line.split("=", 1) for line in probe.stdout.strip().splitlines())
    expected_tmp = (tmp_path / "tmp").resolve()
    assert lines["CONFIG"] == "test-only"
    assert lines["NOSYSTEM"] == "1"
    assert lines["MKTEMP"].startswith(f"{_to_posix_path(expected_tmp)}/")
    assert Path(lines["PYTEMP"]).resolve() == expected_tmp


def test_all_third_party_actions_pinned_by_40_char_sha_within_allowlist():
    uses_line_pattern = re.compile(
        r"^\s*-?\s*uses:\s*([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)@([0-9a-f]{40})\s*#\s*(v[0-9]+\.[0-9]+\.[0-9]+)\s*$"
    )
    local_workflow_uses_pattern = re.compile(
        r"^\s*uses:\s*(\./\.github/workflows/[A-Za-z0-9_.-]+\.yml)\s*$"
    )
    found_actions: set[str] = set()
    found_local_workflows: set[str] = set()

    for wf_path in (CI_WORKFLOW, SECRET_SCAN_WORKFLOW, GITEE_SYNC_WORKFLOW):
        raw = wf_path.read_text(encoding="utf-8")
        assert "gitleaks-action" not in raw
        parsed = _load_workflow(wf_path)

        for job_id, job in parsed["jobs"].items():
            if "uses" in job:
                local_ref = job["uses"]
                assert local_ref in APPROVED_LOCAL_REUSABLE_WORKFLOWS, (
                    f"{wf_path.name}:{job_id} 使用了未批准的可复用工作流：{local_ref}"
                )
                assert "steps" not in job, (
                    f"{wf_path.name}:{job_id} 调用可复用工作流时不得定义 steps"
                )
                target_wf = ROOT / local_ref.removeprefix("./")
                assert target_wf.is_file(), f"引用的本地可复用工作流不存在：{local_ref}"
                target_triggers = _workflow_triggers(_load_workflow(target_wf))
                assert "workflow_call" in target_triggers, (
                    f"{target_wf.name} 必须声明 workflow_call 才可被其他工作流复用"
                )
                found_local_workflows.add(local_ref)
                continue

            for step in job["steps"]:
                if "uses" not in step:
                    continue
                uses_value = step["uses"]
                assert "@" in uses_value, f"{wf_path.name}:{job_id} 缺少固定提交 SHA：{uses_value}"
                repo, ref = uses_value.split("@", 1)
                assert re.fullmatch(r"[0-9a-f]{40}", ref), (
                    f"{wf_path.name}:{job_id} 的 Action 必须按 40 位提交 SHA 钉死：{uses_value}"
                )
                assert repo in APPROVED_ACTIONS, (
                    f"{wf_path.name}:{job_id} 使用了未批准的第三方 Action：{repo}"
                )
                expected_sha, _ = APPROVED_ACTIONS[repo]
                assert ref == expected_sha, (
                    f"{wf_path.name}:{job_id} 的 {repo} SHA 不匹配：{ref} != {expected_sha}"
                )
                found_actions.add(repo)

        for line in raw.splitlines():
            if re.match(r"^\s*-?\s*uses:", line):
                local_match = local_workflow_uses_pattern.match(line)
                if local_match is not None:
                    assert local_match.group(1) in APPROVED_LOCAL_REUSABLE_WORKFLOWS, (
                        f"{wf_path.name} 引用了未批准的本地工作流：{line}"
                    )
                    continue
                match = uses_line_pattern.match(line)
                assert match is not None, f"{wf_path.name} 的 uses 行格式不规范：{line}"
                repo, sha, version = match.groups()
                assert APPROVED_ACTIONS[repo] == (sha, version), (
                    f"{wf_path.name} 的 Action 版本注释与钉死提交不一致：{line}"
                )

    assert found_actions == set(APPROVED_ACTIONS)
    assert found_local_workflows == set(APPROVED_LOCAL_REUSABLE_WORKFLOWS)


def test_pr_workflows_least_privilege_and_zero_secrets():
    for wf_path in (CI_WORKFLOW, SECRET_SCAN_WORKFLOW):
        raw = wf_path.read_text(encoding="utf-8")
        _assert_no_secret_references(raw, label=wf_path.name)
        parsed = _load_workflow(wf_path)
        assert parsed["permissions"] == {"contents": "read"}
        for job_id, job in parsed["jobs"].items():
            assert "permissions" not in job, (
                f"{wf_path.name}:{job_id} 不得覆盖顶层 contents: read 权限"
            )


@pytest.mark.parametrize(
    ("label", "snippet"),
    [
        ("dot-access", "env:\n  KEY: ${{ secrets.GITEE_SSH_PRIVATE_KEY }}\n"),
        ("bracket-access", "env:\n  KEY: ${{ secrets['GITEE_SSH_PRIVATE_KEY'] }}\n"),
        ("tojson-secrets", "env:\n  DUMP: ${{ toJSON(secrets) }}\n"),
    ],
)
def test_pr_secret_reference_guard_rejects_all_forms(label: str, snippet: str):
    with pytest.raises(AssertionError, match="不得引用任何 secret"):
        _assert_no_secret_references(snippet, label=label)


def test_gitee_sync_workflow_security_and_protection_contract():
    raw = GITEE_SYNC_WORKFLOW.read_text(encoding="utf-8")
    parsed = _load_workflow(GITEE_SYNC_WORKFLOW)
    triggers = _workflow_triggers(parsed)

    assert parsed["permissions"] == {"contents": "read", "actions": "read"}
    assert parsed["concurrency"] == {"group": "gitee-sync", "cancel-in-progress": False}

    assert triggers["workflow_run"]["workflows"] == ["CI"]
    assert triggers["workflow_run"]["types"] == ["completed"]
    assert triggers["workflow_run"]["branches"] == ["main"]
    assert triggers["push"] == {"tags": ["v*"]}
    assert set(triggers["workflow_dispatch"]["inputs"]) == {"ref"}
    assert triggers["workflow_dispatch"]["inputs"]["ref"]["required"] is True

    sync_job = parsed["jobs"]["sync"]
    assert sync_job["environment"] == "gitee-mirror"
    job_if = sync_job["if"]
    assert "github.repository == 'dushanaicode/dushan-ai-native'" in job_if
    assert "vars.GITEE_MIRROR_ENABLED == 'true'" in job_if
    assert "github.event.workflow_run.status == 'completed'" in job_if
    assert "github.event.workflow_run.conclusion == 'success'" in job_if
    assert "github.event.workflow_run.event == 'push'" in job_if
    assert "github.event.workflow_run.head_branch == 'main'" in job_if
    assert "github.event.deleted != true" in job_if

    step = _extract_step(GITEE_SYNC_WORKFLOW, "sync", "mirror-ref")
    assert step["env"]["WORKFLOW_RUN_ID"] == "${{ github.event.workflow_run.id }}"
    assert step["env"]["WORKFLOW_RUN_STATUS"] == "${{ github.event.workflow_run.status }}"
    for job_name in REQUIRED_CI_MIRROR_JOB_NAMES:
        assert job_name in step["run"]
    assert step["env"]["TARGET_REMOTE_URL"] == "git@gitee.com:dushan-ai/dushan-ai-native.git"
    assert (
        step["env"]["SOURCE_REMOTE_URL"] == "https://github.com/dushanaicode/dushan-ai-native.git"
    )
    assert step["env"]["GITEE_SSH_PRIVATE_KEY"] == "${{ secrets.GITEE_SSH_PRIVATE_KEY }}"
    assert GITEE_KNOWN_HOST in raw
    assert "StrictHostKeyChecking=yes" in raw

    for forbidden in (
        "+refs/",
        "--force",
        "--force-with-lease",
        "--mirror",
        "refs/heads/*:",
        ":refs/heads/*",
        "refs/tags/*:",
        ":refs/tags/*",
        "branches: ['**']",
        "tags: ['**']",
    ):
        assert forbidden not in raw, f"gitee-sync.yml 不得包含禁止的强推或通配写法：{forbidden}"

    push_lines = [
        line.strip()
        for line in step["run"].splitlines()
        if re.search(r"\bgit\b.*\bpush\b", line) and not line.strip().startswith("#")
    ]
    assert push_lines == ['git -C "$REPO_DIR" push "$TARGET_REMOTE_URL" "$PUSH_SPEC"']


def test_secret_scan_concurrency_separates_standalone_and_ci_runs():
    ci = _load_workflow(CI_WORKFLOW)
    scan = _load_workflow(SECRET_SCAN_WORKFLOW)
    scan_group = scan["concurrency"]["group"]
    assert "${{ github.workflow }}" in scan_group
    assert scan_group != ci["concurrency"]["group"]
    assert scan["name"] != ci["name"]


@pytest.mark.parametrize(
    ("changed_path", "expected_areas"),
    [
        ("dushan-frontend/scripts/deploy/Dockerfile", {"backend", "frontend"}),
        ("dushan-frontend/package.json", {"frontend"}),
        ("dushan-mall/package.json", {"mall"}),
        ("dushan-backend/framework/starter_ip/resources/area.csv", {"backend", "mall"}),
        ("dushan-test/module_trade/contracts/member.json", {"backend", "mall"}),
        ("dushan-test/module_pay/contracts/member.json", {"backend", "mall"}),
        ("dushan-test/module_product/controller/test_product_contract.py", {"backend", "mall"}),
        (".github/workflows/ci.yml", {"backend", "frontend", "mall", "deskbase"}),
        ("dushan-backend/sql/mysql/trade/01_trade_data.sql", {"backend"}),
        ("dushan-test/module_trade/test_trade_models.py", {"backend"}),
        ("dushan-backend/sql/mysql/ai/00_module_ai.sql", {"backend"}),
        ("dushan-test/module_ai/tool/test_catalog.py", {"backend"}),
    ],
)
def test_path_filters_select_deployment_checks(changed_path: str, expected_areas: set[str]):
    step = _extract_step(CI_WORKFLOW, "changes", "filter")
    filters = yaml.safe_load(step["with"]["filters"])
    assert {
        area
        for area, patterns in filters.items()
        if any(fnmatchcase(changed_path, pattern) for pattern in patterns)
    } == expected_areas


def test_ci_workflow_commands_match_repository_configuration():
    ci = _load_workflow(CI_WORKFLOW)
    triggers = _workflow_triggers(ci)
    assert ci["name"] == "CI"
    assert "pull_request" in triggers
    assert triggers["push"] == {"branches": ["main"]}

    jobs = ci["jobs"]
    assert set(jobs) == {
        "changes",
        "license-metadata",
        "secret-scan",
        "backend-lint",
        "backend",
        "frontend",
        "deskbase",
        "mall",
        "ci-gate",
    }

    # 校验各作业时限与可复用凭据扫描接入。
    assert jobs["changes"]["timeout-minutes"] == 10
    assert jobs["license-metadata"]["timeout-minutes"] == 10
    assert jobs["secret-scan"]["uses"] == "./.github/workflows/secret-scan.yml"
    assert "needs" not in jobs["secret-scan"]
    assert "if" not in jobs["secret-scan"]
    assert jobs["backend-lint"]["timeout-minutes"] == 15
    assert jobs["backend"]["timeout-minutes"] == 60
    assert jobs["frontend"]["timeout-minutes"] == 60
    assert jobs["deskbase"]["timeout-minutes"] == 90
    assert jobs["mall"]["timeout-minutes"] == 20
    assert jobs["ci-gate"]["timeout-minutes"] == 5

    # 独立扫描覆盖其他分支和标签。CI 复用时须按工作流分组，避免同一 PR 上两次扫描互相取消。
    secret_scan_wf = _load_workflow(SECRET_SCAN_WORKFLOW)
    secret_scan_triggers = _workflow_triggers(secret_scan_wf)
    assert {"pull_request", "push", "workflow_call"} <= set(secret_scan_triggers)
    assert secret_scan_wf["jobs"]["secret-scan"]["timeout-minutes"] == 15
    expected_reusable_job_name = (
        f"{jobs['secret-scan']['name']} / {secret_scan_wf['jobs']['secret-scan']['name']}"
    )
    assert REQUIRED_CI_MIRROR_JOB_NAMES == (jobs["ci-gate"]["name"], expected_reusable_job_name)

    # 许可与元数据检查每次必跑，不依赖路径过滤。
    assert "needs" not in jobs["license-metadata"]
    assert "if" not in jobs["license-metadata"]

    # 路径过滤使用空 token 走本地 git diff，保证只读 contents: read 权限足够，
    # 前端镜像构建文件、扫描规则和第三方声明由 backend 的 deployment 分片校验，
    # frontend、mall 与 deskbase 均监听根目录 LICENSE 与 THIRD-PARTY-NOTICES 变更。
    filter_step = _extract_step(CI_WORKFLOW, "changes", "filter")
    assert filter_step["with"]["token"] == ""
    path_filters = yaml.safe_load(filter_step["with"]["filters"])
    assert jobs["changes"]["outputs"]["backend"] == "${{ steps.filter.outputs.backend }}"
    assert jobs["changes"]["outputs"]["mall"] == "${{ steps.filter.outputs.mall }}"
    assert "dushan-frontend/scripts/deploy/**" in path_filters["backend"]
    assert ".gitleaks.toml" in path_filters["backend"]
    assert "THIRD-PARTY-NOTICES" in path_filters["backend"]
    assert (ROOT / "dushan-test" / "deployment" / "test_github_workflows.py").is_file()
    assert (ROOT / "dushan-test" / "deployment" / "test_third_party_notices.py").is_file()
    assert "LICENSE" in path_filters["frontend"]
    assert "THIRD-PARTY-NOTICES" in path_filters["frontend"]
    assert "LICENSE" in path_filters["mall"]
    assert "THIRD-PARTY-NOTICES" in path_filters["mall"]
    assert "LICENSE" in path_filters["deskbase"]
    assert "THIRD-PARTY-NOTICES" in path_filters["deskbase"]

    # 后端 Ruff 检查独立运行在 backend-lint，不在 8 个测试分片重复执行。
    assert jobs["backend-lint"]["needs"] == "changes"
    assert jobs["backend-lint"]["if"] == "needs.changes.outputs.backend == 'true'"
    backend_lint_runs = "\n".join(
        step["run"] for step in jobs["backend-lint"]["steps"] if "run" in step
    )
    assert "dushan-test/requirements.txt" in backend_lint_runs
    assert re.search(r'ruff"?\s+check\b', backend_lint_runs)
    assert re.search(r'ruff"?\s+format\s+--check\b', backend_lint_runs)
    assert "pytest" not in backend_lint_runs

    # 后端测试按 dushan-test/pytest.ini 的 testpaths 拆成并行分片，并安装 database-domestic。
    assert (ROOT / "dushan-backend" / "poetry.lock").is_file()
    assert (ROOT / "dushan-test" / "requirements.txt").is_file()
    pytest_ini_path = ROOT / "dushan-test" / "pytest.ini"
    assert pytest_ini_path.is_file()
    ini_parser = configparser.ConfigParser()
    ini_parser.read(pytest_ini_path, encoding="utf-8")
    expected_suites = [
        item.strip() for item in ini_parser["pytest"]["testpaths"].splitlines() if item.strip()
    ]
    assert expected_suites == [
        "server",
        "framework",
        "module_system",
        "module_infra",
        "module_member",
        "module_crm",
        "module_im",
        "module_pay",
        "module_product",
        "module_trade",
        "module_ai",
        "deployment",
    ]

    backend_job = jobs["backend"]
    assert backend_job["needs"] == "changes"
    assert backend_job["if"] == "needs.changes.outputs.backend == 'true'"
    assert backend_job["strategy"]["fail-fast"] is False
    assert backend_job["strategy"]["matrix"]["suite"] == expected_suites

    backend_runs = "\n".join(step["run"] for step in backend_job["steps"] if "run" in step)
    assert re.search(r'poetry"?\s+check\s+--lock', backend_runs)
    assert re.search(
        r'poetry"?\s+install\s+--only\s+main,core,database-domestic\s+--no-root\s+--no-interaction',
        backend_runs,
    )
    assert "dushan-test/requirements.txt" in backend_runs
    assert "ruff check" not in backend_runs
    assert "ruff format" not in backend_runs

    shard_step = _extract_step(CI_WORKFLOW, "backend", "run-pytest-shard")
    assert shard_step["working-directory"] == "dushan-test"
    assert shard_step["env"]["SUITE"] == "${{ matrix.suite }}"
    shard_run = shard_step["run"]
    assert "../dushan-backend/.venv/bin/python -B -m pytest" in shard_run
    assert "-p pytest_asyncio.plugin" in shard_run
    assert "-c pytest.ini" in shard_run
    assert '-m "not smoke"' in shard_run
    assert '"$SUITE"' in shard_run
    assert "${SUITE}" in shard_run
    assert "--basetemp" in shard_run
    assert "cache_dir=" in shard_run

    # 前端命令与 pnpm 版本对齐 dushan-frontend/package.json。
    frontend_pkg = json.loads(
        (ROOT / "dushan-frontend" / "package.json").read_text(encoding="utf-8")
    )
    assert "check" in frontend_pkg["scripts"]
    assert "build:ele" in frontend_pkg["scripts"]
    frontend_pnpm_step = next(
        step
        for step in jobs["frontend"]["steps"]
        if "uses" in step and "pnpm/action-setup@" in step["uses"]
    )
    assert f"pnpm@{frontend_pnpm_step['with']['version']}" == frontend_pkg["packageManager"]
    frontend_runs = "\n".join(step["run"] for step in jobs["frontend"]["steps"] if "run" in step)
    assert "pnpm install --frozen-lockfile" in frontend_runs
    assert "pnpm run check" in frontend_runs
    assert "pnpm run build:ele" in frontend_runs

    # DeskBase 命令、pnpm 版本与 rust-toolchain.toml 对齐。
    deskbase_pkg = json.loads(
        (ROOT / "dushan-deskbase" / "package.json").read_text(encoding="utf-8")
    )
    assert "check" in deskbase_pkg["scripts"]
    assert "test" in deskbase_pkg["scripts"]
    rust_toolchain = tomllib.loads(
        (ROOT / "dushan-deskbase" / "rust-toolchain.toml").read_text(encoding="utf-8")
    )
    assert rust_toolchain["toolchain"]["channel"] == "stable"
    deskbase_pnpm_step = next(
        step
        for step in jobs["deskbase"]["steps"]
        if "uses" in step and "pnpm/action-setup@" in step["uses"]
    )
    assert f"pnpm@{deskbase_pnpm_step['with']['version']}" == deskbase_pkg["packageManager"]
    deskbase_runs = "\n".join(step["run"] for step in jobs["deskbase"]["steps"] if "run" in step)
    assert "rustup" in deskbase_runs
    assert "rust-toolchain.toml" in deskbase_runs
    assert "pnpm install --frozen-lockfile" in deskbase_runs
    assert "pnpm run check" in deskbase_runs
    assert "pnpm run test" in deskbase_runs

    # 手机商城的 pnpm 版本、检查和双端构建命令与 package.json 对齐。
    mall = jobs["mall"]
    assert mall["needs"] == "changes"
    assert mall["if"] == "needs.changes.outputs.mall == 'true'"
    mall_pkg = json.loads((ROOT / "dushan-mall" / "package.json").read_text(encoding="utf-8"))
    mall_pnpm_step = next(
        step for step in mall["steps"] if "uses" in step and "pnpm/action-setup@" in step["uses"]
    )
    assert f"pnpm@{mall_pnpm_step['with']['version']}" == mall_pkg["packageManager"]
    mall_step = next(step for step in mall["steps"] if "run" in step)
    assert mall_step["working-directory"] == "dushan-mall"
    assert mall_step["env"]["VITE_API_ORIGIN"] == "https://mall.invalid"
    mall_commands = mall_step["run"].splitlines()
    assert "pnpm install --frozen-lockfile" in mall_commands
    for script in ("typecheck", "test", "build:h5", "build:mp-weixin"):
        assert script in mall_pkg["scripts"]
        assert f"pnpm run {script}" in mall_commands

    # 聚合检查覆盖全部 8 个上游 job（含 secret-scan、backend-lint 与 backend 矩阵）且始终运行。
    gate = jobs["ci-gate"]
    assert gate["if"] == "always()"
    assert set(gate["needs"]) == {
        "changes",
        "license-metadata",
        "secret-scan",
        "backend-lint",
        "backend",
        "frontend",
        "deskbase",
        "mall",
    }
    gate_step = _extract_step(CI_WORKFLOW, "ci-gate", "evaluate-gate")
    assert gate_step["env"]["SECRET_SCAN_RESULT"] == "${{ needs.secret-scan.result }}"
    assert gate_step["env"]["BACKEND_NEEDED"] == "${{ needs.changes.outputs.backend }}"
    assert gate_step["env"]["BACKEND_LINT_RESULT"] == "${{ needs.backend-lint.result }}"
    assert gate_step["env"]["BACKEND_RESULT"] == "${{ needs.backend.result }}"
    assert gate_step["env"]["MALL_NEEDED"] == "${{ needs.changes.outputs.mall }}"
    assert gate_step["env"]["MALL_RESULT"] == "${{ needs.mall.result }}"

    # 后端安装与离线测试命令统一在根 AGENTS.md 维护，与 CI 保持一致。
    for doc_name in ("AGENTS.md",):
        doc_text = (ROOT / doc_name).read_text(encoding="utf-8")
        assert (
            "poetry install --only main,core,database-domestic --no-root --no-interaction"
            in doc_text
        ), f"{doc_name} 须包含与 CI 一致的 database-domestic 安装命令"
        assert "cd dushan-test" in doc_text, f"{doc_name} 须在 dushan-test 目录下运行离线测试"
        assert '-c pytest.ini -m "not smoke"' in doc_text, (
            f'{doc_name} 离线测试命令须使用 -c pytest.ini -m "not smoke"'
        )


def test_all_inline_bash_scripts_pass_syntax_check(tmp_path: Path):
    bash = _require_git_bash()
    checked = 0
    for wf_path in (CI_WORKFLOW, SECRET_SCAN_WORKFLOW, GITEE_SYNC_WORKFLOW):
        parsed = _load_workflow(wf_path)
        for job_id, job in parsed["jobs"].items():
            if "uses" in job:
                continue
            for index, step in enumerate(job["steps"]):
                if "run" not in step:
                    continue
                if "shell" not in step or step["shell"] != "bash":
                    continue
                script_file = tmp_path / f"{wf_path.stem}-{job_id}-{index}.sh"
                script_file.write_text(step["run"], encoding="utf-8", newline="\n")
                result = subprocess.run(
                    [bash, "-n", _to_posix_path(script_file)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=10,
                    check=False,
                )
                assert result.returncode == 0, (
                    f"{wf_path.name}:{job_id}[{index}] bash 语法错误：\n{result.stderr}"
                )
                checked += 1
    assert checked >= 9


def test_all_inline_pwsh_scripts_pass_syntax_check(tmp_path: Path):
    checked = 0
    for wf_path in (CI_WORKFLOW, SECRET_SCAN_WORKFLOW, GITEE_SYNC_WORKFLOW):
        parsed = _load_workflow(wf_path)
        for job_id, job in parsed["jobs"].items():
            if "uses" in job:
                continue
            for index, step in enumerate(job["steps"]):
                if "run" not in step:
                    continue
                if "shell" not in step or step["shell"] != "pwsh":
                    continue
                script_file = tmp_path / f"{wf_path.stem}-{job_id}-{index}.ps1"
                script_file.write_text(step["run"], encoding="utf-8", newline="\n")
                result = _check_pwsh_syntax(script_file, parser_dir=tmp_path)
                assert result.returncode == 0, (
                    f"{wf_path.name}:{job_id}[{index}] pwsh 语法错误：\n{result.stderr}"
                )
                checked += 1
    assert checked >= 4


def test_pwsh_syntax_check_rejects_malformed_script(tmp_path: Path):
    bad_script = tmp_path / "broken.ps1"
    bad_script.write_text("if ($true { Write-Output 'unclosed'\n", encoding="utf-8", newline="\n")
    result = _check_pwsh_syntax(bad_script, parser_dir=tmp_path)
    assert result.returncode != 0
    assert result.stderr.strip() != ""


@pytest.mark.parametrize(
    ("env_state", "expected_ok"),
    [
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "true",
                "BACKEND_LINT_RESULT": "success",
                "BACKEND_RESULT": "success",
                "FRONTEND_NEEDED": "true",
                "FRONTEND_RESULT": "success",
                "MALL_NEEDED": "true",
                "MALL_RESULT": "success",
                "DESKBASE_NEEDED": "true",
                "DESKBASE_RESULT": "success",
            },
            True,
        ),
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "false",
                "BACKEND_LINT_RESULT": "skipped",
                "BACKEND_RESULT": "skipped",
                "FRONTEND_NEEDED": "true",
                "FRONTEND_RESULT": "success",
                "MALL_NEEDED": "false",
                "MALL_RESULT": "skipped",
                "DESKBASE_NEEDED": "false",
                "DESKBASE_RESULT": "skipped",
            },
            True,
        ),
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "false",
                "BACKEND_LINT_RESULT": "skipped",
                "BACKEND_RESULT": "skipped",
                "FRONTEND_NEEDED": "false",
                "FRONTEND_RESULT": "skipped",
                "MALL_NEEDED": "false",
                "MALL_RESULT": "skipped",
                "DESKBASE_NEEDED": "false",
                "DESKBASE_RESULT": "skipped",
            },
            True,
        ),
        # 必跑项 secret-scan 未结束、失败、取消、跳过均必须阻断合并。
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "in_progress",
                "BACKEND_NEEDED": "true",
                "BACKEND_LINT_RESULT": "success",
                "BACKEND_RESULT": "success",
                "FRONTEND_NEEDED": "true",
                "FRONTEND_RESULT": "success",
                "MALL_NEEDED": "true",
                "MALL_RESULT": "success",
                "DESKBASE_NEEDED": "true",
                "DESKBASE_RESULT": "success",
            },
            False,
        ),
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "",
                "BACKEND_NEEDED": "true",
                "BACKEND_LINT_RESULT": "success",
                "BACKEND_RESULT": "success",
                "FRONTEND_NEEDED": "true",
                "FRONTEND_RESULT": "success",
                "MALL_NEEDED": "true",
                "MALL_RESULT": "success",
                "DESKBASE_NEEDED": "true",
                "DESKBASE_RESULT": "success",
            },
            False,
        ),
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "failure",
                "BACKEND_NEEDED": "true",
                "BACKEND_LINT_RESULT": "success",
                "BACKEND_RESULT": "success",
                "FRONTEND_NEEDED": "true",
                "FRONTEND_RESULT": "success",
                "MALL_NEEDED": "true",
                "MALL_RESULT": "success",
                "DESKBASE_NEEDED": "true",
                "DESKBASE_RESULT": "success",
            },
            False,
        ),
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "cancelled",
                "BACKEND_NEEDED": "true",
                "BACKEND_LINT_RESULT": "success",
                "BACKEND_RESULT": "success",
                "FRONTEND_NEEDED": "true",
                "FRONTEND_RESULT": "success",
                "MALL_NEEDED": "true",
                "MALL_RESULT": "success",
                "DESKBASE_NEEDED": "true",
                "DESKBASE_RESULT": "success",
            },
            False,
        ),
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "skipped",
                "BACKEND_NEEDED": "true",
                "BACKEND_LINT_RESULT": "success",
                "BACKEND_RESULT": "success",
                "FRONTEND_NEEDED": "true",
                "FRONTEND_RESULT": "success",
                "MALL_NEEDED": "true",
                "MALL_RESULT": "success",
                "DESKBASE_NEEDED": "true",
                "DESKBASE_RESULT": "success",
            },
            False,
        ),
        # 必跑项 license-metadata 被跳过、失败或取消均必须阻断合并。
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "skipped",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "false",
                "BACKEND_LINT_RESULT": "skipped",
                "BACKEND_RESULT": "skipped",
                "FRONTEND_NEEDED": "false",
                "FRONTEND_RESULT": "skipped",
                "MALL_NEEDED": "false",
                "MALL_RESULT": "skipped",
                "DESKBASE_NEEDED": "false",
                "DESKBASE_RESULT": "skipped",
            },
            False,
        ),
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "failure",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "false",
                "BACKEND_LINT_RESULT": "skipped",
                "BACKEND_RESULT": "skipped",
                "FRONTEND_NEEDED": "false",
                "FRONTEND_RESULT": "skipped",
                "MALL_NEEDED": "false",
                "MALL_RESULT": "skipped",
                "DESKBASE_NEEDED": "false",
                "DESKBASE_RESULT": "skipped",
            },
            False,
        ),
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "cancelled",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "false",
                "BACKEND_LINT_RESULT": "skipped",
                "BACKEND_RESULT": "skipped",
                "FRONTEND_NEEDED": "false",
                "FRONTEND_RESULT": "skipped",
                "MALL_NEEDED": "false",
                "MALL_RESULT": "skipped",
                "DESKBASE_NEEDED": "false",
                "DESKBASE_RESULT": "skipped",
            },
            False,
        ),
        # changes 失败时聚合必须失败。
        (
            {
                "CHANGES_RESULT": "failure",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "",
                "BACKEND_LINT_RESULT": "skipped",
                "BACKEND_RESULT": "skipped",
                "FRONTEND_NEEDED": "",
                "FRONTEND_RESULT": "skipped",
                "MALL_NEEDED": "",
                "MALL_RESULT": "skipped",
                "DESKBASE_NEEDED": "",
                "DESKBASE_RESULT": "skipped",
            },
            False,
        ),
        # 被路径过滤命中的后端矩阵或 backend-lint 失败、取消或异常跳过均必须失败。
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "true",
                "BACKEND_LINT_RESULT": "success",
                "BACKEND_RESULT": "failure",
                "FRONTEND_NEEDED": "false",
                "FRONTEND_RESULT": "skipped",
                "MALL_NEEDED": "false",
                "MALL_RESULT": "skipped",
                "DESKBASE_NEEDED": "false",
                "DESKBASE_RESULT": "skipped",
            },
            False,
        ),
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "true",
                "BACKEND_LINT_RESULT": "failure",
                "BACKEND_RESULT": "success",
                "FRONTEND_NEEDED": "false",
                "FRONTEND_RESULT": "skipped",
                "MALL_NEEDED": "false",
                "MALL_RESULT": "skipped",
                "DESKBASE_NEEDED": "false",
                "DESKBASE_RESULT": "skipped",
            },
            False,
        ),
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "true",
                "BACKEND_LINT_RESULT": "skipped",
                "BACKEND_RESULT": "success",
                "FRONTEND_NEEDED": "false",
                "FRONTEND_RESULT": "skipped",
                "MALL_NEEDED": "false",
                "MALL_RESULT": "skipped",
                "DESKBASE_NEEDED": "false",
                "DESKBASE_RESULT": "skipped",
            },
            False,
        ),
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "true",
                "BACKEND_LINT_RESULT": "success",
                "BACKEND_RESULT": "cancelled",
                "FRONTEND_NEEDED": "false",
                "FRONTEND_RESULT": "skipped",
                "MALL_NEEDED": "false",
                "MALL_RESULT": "skipped",
                "DESKBASE_NEEDED": "false",
                "DESKBASE_RESULT": "skipped",
            },
            False,
        ),
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "true",
                "BACKEND_LINT_RESULT": "success",
                "BACKEND_RESULT": "skipped",
                "FRONTEND_NEEDED": "false",
                "FRONTEND_RESULT": "skipped",
                "MALL_NEEDED": "false",
                "MALL_RESULT": "skipped",
                "DESKBASE_NEEDED": "false",
                "DESKBASE_RESULT": "skipped",
            },
            False,
        ),
        # 仅命中商城时，失败、取消或异常跳过都必须阻断合并。
        *[
            (
                {
                    "CHANGES_RESULT": "success",
                    "LICENSE_RESULT": "success",
                    "SECRET_SCAN_RESULT": "success",
                    "BACKEND_NEEDED": "false",
                    "BACKEND_LINT_RESULT": "skipped",
                    "BACKEND_RESULT": "skipped",
                    "FRONTEND_NEEDED": "false",
                    "FRONTEND_RESULT": "skipped",
                    "MALL_NEEDED": "true",
                    "MALL_RESULT": mall_result,
                    "DESKBASE_NEEDED": "false",
                    "DESKBASE_RESULT": "skipped",
                },
                False,
            )
            for mall_result in ("failure", "cancelled", "skipped")
        ],
        # 未命中的子任务若出现 failure/cancelled 也必须失败。
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "false",
                "BACKEND_LINT_RESULT": "cancelled",
                "BACKEND_RESULT": "skipped",
                "FRONTEND_NEEDED": "false",
                "FRONTEND_RESULT": "skipped",
                "MALL_NEEDED": "false",
                "MALL_RESULT": "skipped",
                "DESKBASE_NEEDED": "false",
                "DESKBASE_RESULT": "skipped",
            },
            False,
        ),
        (
            {
                "CHANGES_RESULT": "success",
                "LICENSE_RESULT": "success",
                "SECRET_SCAN_RESULT": "success",
                "BACKEND_NEEDED": "false",
                "BACKEND_LINT_RESULT": "skipped",
                "BACKEND_RESULT": "skipped",
                "FRONTEND_NEEDED": "false",
                "FRONTEND_RESULT": "cancelled",
                "MALL_NEEDED": "false",
                "MALL_RESULT": "skipped",
                "DESKBASE_NEEDED": "false",
                "DESKBASE_RESULT": "skipped",
            },
            False,
        ),
    ],
)
def test_ci_gate_aggregation_matrix(tmp_path: Path, env_state: dict[str, str], expected_ok: bool):
    step = _extract_step(CI_WORKFLOW, "ci-gate", "evaluate-gate")
    assert env_state.keys() == step["env"].keys()
    result = _run_bash_script(
        step["run"],
        cwd=tmp_path,
        shim_dir=tmp_path / "bin",
        extra_env=env_state,
    )
    if expected_ok:
        assert result.returncode == 0, result.stdout + result.stderr
    else:
        assert result.returncode == 1, result.stdout + result.stderr
        assert "::error::" in result.stderr
        assert "unbound variable" not in result.stderr


def test_license_metadata_check_passes_on_compliant_fixture(tmp_path: Path):
    step = _extract_step(CI_WORKFLOW, "license-metadata", "verify-license-metadata")
    repo = tmp_path / "repo"
    repo.mkdir()
    _build_compliant_license_tree(repo)

    result = _run_bash_script(
        step["run"],
        cwd=repo,
        shim_dir=tmp_path / "bin",
        extra_env={},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "License and metadata check passed" in result.stdout


@pytest.mark.parametrize(
    ("mutation", "expected_fragment"),
    [
        ("missing_root_license", "Missing required repository root LICENSE"),
        ("root_license_is_directory", "Missing required repository root LICENSE"),
        ("missing_third_party_notices", "Missing required repository root THIRD-PARTY-NOTICES"),
        ("present_frontend_license", "dushan-frontend/LICENSE must not exist"),
        ("npm_other_license", "license must be 'MIT'"),
        ("npm_license_path", "license must be 'MIT'"),
        ("npm_non_string", "license must be 'MIT'"),
        ("npm_missing", "missing required license field"),
        ("python_other_license", "[project].license must be 'MIT'"),
        ("cargo_workspace_other_license", "[workspace.package].license must be 'MIT'"),
        ("cargo_member_not_inherited", "[package].license.workspace must be true"),
        ("cargo_wrong_license_file", "must not declare license-file"),
    ],
)
def test_license_metadata_check_rejects_violations(
    tmp_path: Path, mutation: str, expected_fragment: str
):
    step = _extract_step(CI_WORKFLOW, "license-metadata", "verify-license-metadata")
    repo = tmp_path / "repo"
    repo.mkdir()
    _build_compliant_license_tree(repo)

    if mutation == "missing_root_license":
        (repo / "LICENSE").unlink()
    elif mutation == "root_license_is_directory":
        (repo / "LICENSE").unlink()
        (repo / "LICENSE").mkdir()
    elif mutation == "missing_third_party_notices":
        (repo / "THIRD-PARTY-NOTICES").unlink()
    elif mutation == "present_frontend_license":
        (repo / "dushan-frontend" / "LICENSE").write_text("MIT\n", encoding="utf-8")
    elif mutation == "npm_other_license":
        (repo / "dushan-frontend" / "package.json").write_text(
            json.dumps({"name": "dushan-frontend-monorepo", "license": "ISC"}),
            encoding="utf-8",
        )
    elif mutation == "npm_license_path":
        (repo / "dushan-frontend" / "apps" / "web-ele" / "package.json").write_text(
            json.dumps({"name": "@vben/web-ele", "license": "SEE LICENSE IN ../../../LICENSE"}),
            encoding="utf-8",
        )
    elif mutation == "npm_non_string":
        (repo / "dushan-deskbase" / "package.json").write_text(
            json.dumps({"name": "dushan-deskbase", "license": ["MIT"]}),
            encoding="utf-8",
        )
    elif mutation == "npm_missing":
        (repo / "dushan-deskbase" / "package.json").write_text(
            json.dumps({"name": "dushan-deskbase"}),
            encoding="utf-8",
        )
    elif mutation == "python_other_license":
        (repo / "dushan-backend" / "pyproject.toml").write_text(
            '[project]\nname = "dushan-backend"\nlicense = "ISC"\n',
            encoding="utf-8",
        )
    elif mutation == "cargo_workspace_other_license":
        (repo / "dushan-deskbase" / "Cargo.toml").write_text(
            '[workspace]\nmembers = ["crates/framework"]\n\n'
            '[workspace.package]\nversion = "0.1.0"\nlicense = "ISC"\n',
            encoding="utf-8",
        )
    elif mutation == "cargo_member_not_inherited":
        (repo / "dushan-deskbase" / "crates" / "framework" / "Cargo.toml").write_text(
            '[package]\nname = "deskbase-framework"\nversion = "0.1.0"\nlicense.workspace = false\n',
            encoding="utf-8",
        )
    elif mutation == "cargo_wrong_license_file":
        (repo / "dushan-deskbase" / "Cargo.toml").write_text(
            '[workspace]\nmembers = ["crates/framework"]\n\n'
            '[workspace.package]\nversion = "0.1.0"\nlicense-file = "../LICENSE"\n',
            encoding="utf-8",
        )

    result = _run_bash_script(
        step["run"],
        cwd=repo,
        shim_dir=tmp_path / "bin",
        extra_env={},
    )
    assert result.returncode != 0, f"预期违规夹具 {mutation} 失败，实际通过"
    assert expected_fragment in result.stderr, result.stderr


def test_license_metadata_check_passes_on_current_tree(tmp_path: Path):
    """实证 ci.yml 的许可与元数据检查步骤在当前仓库树上直接通过。"""
    step = _extract_step(CI_WORKFLOW, "license-metadata", "verify-license-metadata")
    result = _run_bash_script(
        step["run"],
        cwd=ROOT,
        shim_dir=tmp_path / "bin",
        extra_env={},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "::error::" not in result.stderr
    assert "License and metadata check passed" in result.stdout


def _unescape_exact_anchored_literal(pattern: str) -> str:
    assert pattern.startswith("^") and pattern.endswith("$"), f"缺少首尾锚点：{pattern!r}"
    return pattern[1:-1].replace(r"\.", ".")


def _validate_gitleaks_config(config: dict[str, Any]) -> None:
    assert set(config.keys()) == {"extend", "allowlists"}, (
        f".gitleaks.toml 顶层只允许 [extend] 与 [[allowlists]]，实际键：{sorted(config.keys())}"
    )

    extend = config["extend"]
    assert isinstance(extend, dict), "[extend] 必须为表"
    assert "disabledRules" not in extend, ".gitleaks.toml 禁止配置 extend.disabledRules"
    assert set(extend.keys()) == {"useDefault"}, (
        f"[extend] 不得包含多余选项：{sorted(extend.keys())}"
    )
    assert extend["useDefault"] is True

    allowlists = config["allowlists"]
    assert isinstance(allowlists, list), "allowlists 必须为数组"
    assert len(allowlists) == len(APPROVED_GITLEAKS_ALLOWLISTS), (
        f"allowlists 条目数必须严格等于 {len(APPROVED_GITLEAKS_ALLOWLISTS)}，实际 {len(allowlists)}"
    )

    expected_keys = {"description", "targetRules", "condition", "paths", "regexes"}
    actual_entries: list[tuple[str, str, str]] = []

    for index, entry in enumerate(allowlists):
        assert isinstance(entry, dict), f"allowlists[{index}] 必须为表"
        line_target = index >= 6
        keys = expected_keys | {"regexTarget"} if line_target else expected_keys
        assert set(entry.keys()) == keys, (
            f"allowlists[{index}] 仅允许字段 {sorted(keys)}，实际 {sorted(entry.keys())}"
        )
        assert isinstance(entry["description"], str) and entry["description"].strip(), (
            f"allowlists[{index}] 必须写明非空 description"
        )
        assert entry["condition"] == "AND", f"allowlists[{index}] 必须设置 condition = 'AND'"

        target_rules = entry["targetRules"]
        assert (
            isinstance(target_rules, list)
            and len(target_rules) == 1
            and isinstance(target_rules[0], str)
            and target_rules[0].strip()
        ), f"allowlists[{index}] 的 targetRules 必须恰好包含 1 条规则 ID"

        paths = entry["paths"]
        assert isinstance(paths, list) and len(paths) == 1 and isinstance(paths[0], str), (
            f"allowlists[{index}] 的 paths 必须恰好包含 1 条规则"
        )
        path_pattern = paths[0]
        assert path_pattern.startswith("^") and path_pattern.endswith("$"), (
            f"allowlists[{index}] 的 paths 必须以 ^ 开头且以 $ 结尾：{path_pattern!r}"
        )
        re.compile(path_pattern)
        target_file = ROOT / _unescape_exact_anchored_literal(path_pattern)
        assert target_file.is_file(), f"allowlists[{index}] 指向的文件不存在：{target_file}"

        regexes = entry["regexes"]
        assert isinstance(regexes, list) and len(regexes) == 1 and isinstance(regexes[0], str), (
            f"allowlists[{index}] 的 regexes 必须恰好包含 1 条规则"
        )
        regex_pattern = regexes[0]
        if line_target:
            assert entry["regexTarget"] == "line"
        start = "(?m)^" if line_target else "^"
        assert regex_pattern.startswith(start) and regex_pattern.endswith("$"), (
            f"allowlists[{index}] 的 regexes 必须以 ^ 开头且以 $ 结尾：{regex_pattern!r}"
        )
        re.compile(regex_pattern)

        regex_digest = hashlib.sha256(regex_pattern.encode("utf-8")).hexdigest()
        actual_entries.append((target_rules[0], path_pattern, regex_digest))

    assert tuple(actual_entries) == APPROVED_GITLEAKS_ALLOWLISTS, (
        "allowlists 条目与已批准清单不一致（规则 ID、完整路径或取值摘要发生变化）"
    )


def _matches_any_allowlist_entry(
    config: dict[str, Any], *, rule_id: str, rel_path: str, secret_value: str
) -> bool:
    for entry in config["allowlists"]:
        assert entry["condition"] == "AND"
        if rule_id not in entry["targetRules"]:
            continue
        path_matched = any(re.search(pattern, rel_path) for pattern in entry["paths"])
        value_matched = any(re.search(pattern, secret_value) for pattern in entry["regexes"])
        if path_matched and value_matched:
            return True
    return False


def test_gitleaks_config_extends_defaults_with_strict_anchored_allowlists():
    assert GITLEAKS_CONFIG.is_file(), "缺少仓库根目录 .gitleaks.toml"
    config = tomllib.loads(GITLEAKS_CONFIG.read_text(encoding="utf-8"))
    _validate_gitleaks_config(config)


@pytest.mark.parametrize(
    "mutation",
    [
        "change_line_target",
        "drop_line_target",
        "widen_first_path",
        "widen_first_regex",
        "append_second_rule",
        "extend_disabled_rules",
        "extend_extra_option",
        "top_level_extra_option",
        "entry_extra_option",
        "add_entry",
        "remove_entry",
        "same_path_different_value",
        "different_path_same_value",
    ],
)
def test_gitleaks_allowlist_validator_rejects_widening_extra_options_and_count_changes(
    mutation: str,
):
    config = tomllib.loads(GITLEAKS_CONFIG.read_text(encoding="utf-8"))
    mutated = copy.deepcopy(config)

    if mutation == "change_line_target":
        mutated["allowlists"][-1]["regexTarget"] = "secret"
    elif mutation == "drop_line_target":
        del mutated["allowlists"][-1]["regexTarget"]
    elif mutation == "widen_first_path":
        mutated["allowlists"][0]["paths"] = ["^.*$"]
    elif mutation == "widen_first_regex":
        mutated["allowlists"][0]["regexes"] = ["^.*$"]
    elif mutation == "append_second_rule":
        mutated["allowlists"][0]["targetRules"].append("jwt")
    elif mutation == "extend_disabled_rules":
        mutated["extend"]["disabledRules"] = ["generic-api-key"]
    elif mutation == "extend_extra_option":
        mutated["extend"]["path"] = "other.toml"
    elif mutation == "top_level_extra_option":
        mutated["stopwords"] = ["example"]
    elif mutation == "entry_extra_option":
        mutated["allowlists"][0]["stopwords"] = ["example"]
    elif mutation == "add_entry":
        mutated["allowlists"].append(copy.deepcopy(mutated["allowlists"][0]))
    elif mutation == "remove_entry":
        mutated["allowlists"].pop()
    elif mutation == "same_path_different_value":
        mutated["allowlists"][0]["regexes"] = ["^other_value_not_approved$"]
    elif mutation == "different_path_same_value":
        mutated["allowlists"][0]["paths"] = [r"^dushan-backend/app\.py$"]

    with pytest.raises(AssertionError):
        _validate_gitleaks_config(mutated)


def test_gitleaks_allowlist_entries_reject_same_path_new_value_and_other_path_same_value():
    config = tomllib.loads(GITLEAKS_CONFIG.read_text(encoding="utf-8"))
    _validate_gitleaks_config(config)

    for entry in config["allowlists"]:
        rule_id = entry["targetRules"][0]
        exact_path = _unescape_exact_anchored_literal(entry["paths"][0])
        if exact_path == "dushan-test/deployment/test_github_workflows.py":
            # 直接匹配本文件中的样本行，避免复制样本再次触发扫描。
            (exact_value,) = (
                line
                for line in Path(__file__).read_text(encoding="utf-8").splitlines()
                if re.fullmatch(entry["regexes"][0], line)
            )
        elif "regexTarget" in entry:
            exact_value = _GITLEAKS_LINE_SAMPLES[exact_path]
        else:
            exact_value = _unescape_exact_anchored_literal(entry["regexes"][0])

        assert _matches_any_allowlist_entry(
            config, rule_id=rule_id, rel_path=exact_path, secret_value=exact_value
        )
        # 反例 1：同路径换取值，不得放行。
        assert not _matches_any_allowlist_entry(
            config,
            rule_id=rule_id,
            rel_path=exact_path,
            secret_value=f"{exact_value}-changed",
        )
        # 反例 2：不同路径同取值，不得放行。
        assert not _matches_any_allowlist_entry(
            config,
            rule_id=rule_id,
            rel_path=f"other-dir/{exact_path}",
            secret_value=exact_value,
        )
        assert not _matches_any_allowlist_entry(
            config,
            rule_id=rule_id,
            rel_path=f"{exact_path}.copy",
            secret_value=exact_value,
        )
        # 反例 3：同路径同取值换规则，不得放行。
        assert not _matches_any_allowlist_entry(
            config,
            rule_id="aws-access-token",
            rel_path=exact_path,
            secret_value=exact_value,
        )


def _build_gitleaks_tarball(archive_path: Path, binary_content: bytes) -> str:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        info = tarfile.TarInfo(name="gitleaks")
        info.size = len(binary_content)
        info.mode = 0o755
        tar.addfile(info, io.BytesIO(binary_content))
    raw = buffer.getvalue()
    archive_path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def test_secret_scan_install_verifies_sha256_before_extraction(tmp_path: Path):
    raw_yaml = SECRET_SCAN_WORKFLOW.read_text(encoding="utf-8")
    assert "v8.30.1" in raw_yaml
    assert "checksums" in raw_yaml.lower()

    step = _extract_step(SECRET_SCAN_WORKFLOW, "secret-scan", "install-gitleaks")
    assert step["env"]["GITLEAKS_URL"] == GITLEAKS_URL
    assert step["env"]["GITLEAKS_SHA256"] == GITLEAKS_SHA256

    archive = tmp_path / "fake-gitleaks.tar.gz"
    archive_sha = _build_gitleaks_tarball(archive, b"#!/usr/bin/env bash\necho fake-gitleaks\n")
    archive_posix = _to_posix_path(archive)

    shim_dir = tmp_path / "bin"
    shim_dir.mkdir()
    _write_executable(
        shim_dir / "curl",
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'out=""\n'
        "while [[ $# -gt 0 ]]; do\n"
        '  if [[ "$1" == "-o" ]]; then out="$2"; shift 2; else shift; fi\n'
        "done\n"
        f'cp "{archive_posix}" "$out"\n',
    )

    runner_temp = tmp_path / "runner-temp"
    runner_temp.mkdir()
    github_path = tmp_path / "github-path.txt"
    github_path.write_text("", encoding="utf-8")

    # 校验值不符时必须在解压前直接失败，不得留下可执行文件。
    bad_result = _run_bash_script(
        step["run"],
        cwd=tmp_path,
        shim_dir=shim_dir,
        extra_env={
            "RUNNER_TEMP": _to_posix_path(runner_temp),
            "GITHUB_PATH": _to_posix_path(github_path),
            "GITLEAKS_URL": GITLEAKS_URL,
            "GITLEAKS_SHA256": GITLEAKS_SHA256,
        },
    )
    assert bad_result.returncode != 0
    assert not (runner_temp / "gitleaks" / "gitleaks").exists()
    assert github_path.read_text(encoding="utf-8").strip() == ""

    # 校验值一致时解压 gitleaks 并写入 GITHUB_PATH。
    ok_result = _run_bash_script(
        step["run"],
        cwd=tmp_path,
        shim_dir=shim_dir,
        extra_env={
            "RUNNER_TEMP": _to_posix_path(runner_temp),
            "GITHUB_PATH": _to_posix_path(github_path),
            "GITLEAKS_URL": GITLEAKS_URL,
            "GITLEAKS_SHA256": archive_sha,
        },
    )
    assert ok_result.returncode == 0, ok_result.stdout + ok_result.stderr
    assert (runner_temp / "gitleaks" / "gitleaks").is_file()
    assert _to_posix_path(runner_temp / "gitleaks") in github_path.read_text(encoding="utf-8")


def _install_fake_gitleaks(shim_dir: Path, exit_code: int = 0) -> Path:
    log_file = shim_dir.parent / "gitleaks-args.log"
    log_posix = _to_posix_path(log_file)
    _write_executable(
        shim_dir / "gitleaks",
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        f'printf "%s\\n" "$@" > "{log_posix}"\n'
        f"exit {exit_code}\n",
    )
    return log_file


def test_secret_scan_ranges_and_redaction(tmp_path: Path):
    step = _extract_step(SECRET_SCAN_WORKFLOW, "secret-scan", "run-gitleaks")

    # 1. 首次推送到全新仓库（无其他分支）：扫描首推提交。
    initial_repo = tmp_path / "initial"
    _init_work_repo(initial_repo)
    c1 = _commit_file(initial_repo, "README.md", "init\n", "initial commit")
    shim1 = tmp_path / "case1" / "bin"
    shim1.mkdir(parents=True)
    args_log1 = _install_fake_gitleaks(shim1, exit_code=0)

    res1 = _run_bash_script(
        step["run"],
        cwd=initial_repo,
        shim_dir=shim1,
        extra_env={
            "EVENT_NAME": "push",
            "PR_BASE_SHA": "",
            "PR_HEAD_SHA": "",
            "PUSH_BEFORE_SHA": ZERO_SHA,
            "PUSH_AFTER_SHA": c1,
            "PUSH_REF": "refs/heads/main",
        },
    )
    assert res1.returncode == 0, res1.stdout + res1.stderr
    args1 = args_log1.read_text(encoding="utf-8").splitlines()
    assert "--redact" in args1
    assert f"--log-opts={c1}" in args1

    # 2. 正常 push（before..after）：仅扫新增提交。
    c2 = _commit_file(initial_repo, "a.txt", "two\n", "second commit")
    shim2 = tmp_path / "case2" / "bin"
    shim2.mkdir(parents=True)
    args_log2 = _install_fake_gitleaks(shim2, exit_code=0)

    res2 = _run_bash_script(
        step["run"],
        cwd=initial_repo,
        shim_dir=shim2,
        extra_env={
            "EVENT_NAME": "push",
            "PR_BASE_SHA": "",
            "PR_HEAD_SHA": "",
            "PUSH_BEFORE_SHA": c1,
            "PUSH_AFTER_SHA": c2,
            "PUSH_REF": "refs/heads/main",
        },
    )
    assert res2.returncode == 0, res2.stdout + res2.stderr
    args2 = args_log2.read_text(encoding="utf-8").splitlines()
    assert "--redact" in args2
    assert f"--log-opts={c1}..{c2}" in args2

    # 3. PR（base..head）：仅扫 PR 新增提交，检出发现时失败。
    _git(initial_repo, "checkout", "-b", "feature/pr")
    c3 = _commit_file(initial_repo, "b.txt", "pr change\n", "pr commit")
    shim3 = tmp_path / "case3" / "bin"
    shim3.mkdir(parents=True)
    args_log3 = _install_fake_gitleaks(shim3, exit_code=1)

    res3 = _run_bash_script(
        step["run"],
        cwd=initial_repo,
        shim_dir=shim3,
        extra_env={
            "EVENT_NAME": "pull_request",
            "PR_BASE_SHA": c2,
            "PR_HEAD_SHA": c3,
            "PUSH_BEFORE_SHA": "",
            "PUSH_AFTER_SHA": "",
            "PUSH_REF": "refs/pull/1/merge",
        },
    )
    assert res3.returncode != 0
    args3 = args_log3.read_text(encoding="utf-8").splitlines()
    assert "--redact" in args3
    assert f"--log-opts={c2}..{c3}" in args3

    # 4. 新建分支（before 全零，仓库已有 main）：对目标可达的全部提交做全量扫描，不得按其他分支排除。
    shim4 = tmp_path / "case4" / "bin"
    shim4.mkdir(parents=True)
    args_log4 = _install_fake_gitleaks(shim4, exit_code=0)

    res4 = _run_bash_script(
        step["run"],
        cwd=initial_repo,
        shim_dir=shim4,
        extra_env={
            "EVENT_NAME": "push",
            "PR_BASE_SHA": "",
            "PR_HEAD_SHA": "",
            "PUSH_BEFORE_SHA": ZERO_SHA,
            "PUSH_AFTER_SHA": c3,
            "PUSH_REF": "refs/heads/feature/pr",
        },
    )
    assert res4.returncode == 0, res4.stdout + res4.stderr
    args4 = args_log4.read_text(encoding="utf-8").splitlines()
    assert "--redact" in args4
    assert f"--log-opts={c3}" in args4
    assert _git(initial_repo, "rev-list", c3).splitlines() == [c3, c2, c1]

    # 5. 两个新分支同时指向同一新提交：不得相互排除导致零扫描，必须对目标可达历史全量扫描并命中失败。
    _git(initial_repo, "branch", "feature/pr-mirror", c3)
    shim5_twin = tmp_path / "case5_twin" / "bin"
    shim5_twin.mkdir(parents=True)
    args_log5_twin = _install_fake_gitleaks(shim5_twin, exit_code=1)

    res5_twin = _run_bash_script(
        step["run"],
        cwd=initial_repo,
        shim_dir=shim5_twin,
        extra_env={
            "EVENT_NAME": "push",
            "PR_BASE_SHA": "",
            "PR_HEAD_SHA": "",
            "PUSH_BEFORE_SHA": ZERO_SHA,
            "PUSH_AFTER_SHA": c3,
            "PUSH_REF": "refs/heads/feature/pr",
        },
    )
    assert res5_twin.returncode != 0
    args5_twin = args_log5_twin.read_text(encoding="utf-8").splitlines()
    assert "--redact" in args5_twin
    assert f"--log-opts={c3}" in args5_twin

    # 6. 新建附注标签与轻量标签指向 main 上既有提交：均须解引用并对目标可达全部提交全量扫描。
    _git(initial_repo, "checkout", "main")
    _git(initial_repo, "tag", "-a", "v0.1.0", "-m", "release 0.1.0", c2)
    tag_obj = _git(initial_repo, "rev-parse", "refs/tags/v0.1.0")
    shim5 = tmp_path / "case5" / "bin"
    shim5.mkdir(parents=True)
    args_log5 = _install_fake_gitleaks(shim5, exit_code=1)

    res5 = _run_bash_script(
        step["run"],
        cwd=initial_repo,
        shim_dir=shim5,
        extra_env={
            "EVENT_NAME": "push",
            "PR_BASE_SHA": "",
            "PR_HEAD_SHA": "",
            "PUSH_BEFORE_SHA": ZERO_SHA,
            "PUSH_AFTER_SHA": tag_obj,
            "PUSH_REF": "refs/tags/v0.1.0",
        },
    )
    assert res5.returncode != 0
    args5 = args_log5.read_text(encoding="utf-8").splitlines()
    assert "--redact" in args5
    assert f"--log-opts={c2}" in args5
    assert _git(initial_repo, "rev-list", c2).splitlines() == [c2, c1]

    shim5_light = tmp_path / "case5_light" / "bin"
    shim5_light.mkdir(parents=True)
    args_log5_light = _install_fake_gitleaks(shim5_light, exit_code=0)
    res5_light = _run_bash_script(
        step["run"],
        cwd=initial_repo,
        shim_dir=shim5_light,
        extra_env={
            "EVENT_NAME": "push",
            "PR_BASE_SHA": "",
            "PR_HEAD_SHA": "",
            "PUSH_BEFORE_SHA": ZERO_SHA,
            "PUSH_AFTER_SHA": c2,
            "PUSH_REF": "refs/tags/v0.1.1",
        },
    )
    assert res5_light.returncode == 0, res5_light.stdout + res5_light.stderr
    args5_light = args_log5_light.read_text(encoding="utf-8").splitlines()
    assert "--redact" in args5_light
    assert f"--log-opts={c2}" in args5_light

    # 更新已有标签（before 非零）同样对目标可达全部提交做全量扫描。
    shim5_moved = tmp_path / "case5_moved" / "bin"
    shim5_moved.mkdir(parents=True)
    args_log5_moved = _install_fake_gitleaks(shim5_moved, exit_code=0)
    res5_moved = _run_bash_script(
        step["run"],
        cwd=initial_repo,
        shim_dir=shim5_moved,
        extra_env={
            "EVENT_NAME": "push",
            "PR_BASE_SHA": "",
            "PR_HEAD_SHA": "",
            "PUSH_BEFORE_SHA": c1,
            "PUSH_AFTER_SHA": c2,
            "PUSH_REF": "refs/tags/v0.1.0",
        },
    )
    assert res5_moved.returncode == 0, res5_moved.stdout + res5_moved.stderr
    args5_moved = args_log5_moved.read_text(encoding="utf-8").splitlines()
    assert "--redact" in args5_moved
    assert f"--log-opts={c2}" in args5_moved

    # 7. 非零 before 对象在本地不可达（如强推后旧提交已被回收）：扩大扫描全部可达历史，宁多扫不漏扫。
    missing_before_sha = "1" * 40
    shim6 = tmp_path / "case6" / "bin"
    shim6.mkdir(parents=True)
    args_log6 = _install_fake_gitleaks(shim6, exit_code=0)

    res6 = _run_bash_script(
        step["run"],
        cwd=initial_repo,
        shim_dir=shim6,
        extra_env={
            "EVENT_NAME": "push",
            "PR_BASE_SHA": "",
            "PR_HEAD_SHA": "",
            "PUSH_BEFORE_SHA": missing_before_sha,
            "PUSH_AFTER_SHA": c2,
            "PUSH_REF": "refs/heads/main",
        },
    )
    assert res6.returncode == 0, res6.stdout + res6.stderr
    args6 = args_log6.read_text(encoding="utf-8").splitlines()
    assert "--redact" in args6
    assert f"--log-opts={c2}" in args6
    assert _git(initial_repo, "rev-list", c2).splitlines() == [c2, c1]


def _setup_mirror_pair(tmp_path: Path) -> tuple[Path, Path, Path, str, str]:
    """创建本地源裸仓库与 Gitee 目标裸仓库，初始共有提交 c1，源仓 main 领先至 c2。"""
    source_bare = tmp_path / "source.git"
    target_bare = tmp_path / "gitee.git"
    work = tmp_path / "work"

    source_bare.mkdir()
    target_bare.mkdir()
    _git(source_bare, "init", "--bare")
    _git(target_bare, "init", "--bare")

    _init_work_repo(work)
    c1 = _commit_file(work, "file.txt", "v1\n", "commit 1")
    _git(work, "remote", "add", "source", str(source_bare))
    _git(work, "remote", "add", "target", str(target_bare))
    _git(work, "push", "source", "main:refs/heads/main")
    _git(work, "push", "target", "main:refs/heads/main")

    # 目标仓库保留一个其他分支，用于验证单引用同步不碰无关引用。
    _git(work, "push", "target", f"{c1}:refs/heads/preserve-only")

    c2 = _commit_file(work, "file.txt", "v2\n", "commit 2")
    _git(work, "push", "source", "main:refs/heads/main")

    # 源仓库额外放一个未批准分支，用于验证不会被顺带推送。
    _git(work, "checkout", "-b", "unapproved-dev")
    _commit_file(work, "dev.txt", "wip\n", "unapproved dev commit")
    _git(work, "push", "source", "unapproved-dev:refs/heads/unapproved-dev")
    _git(work, "checkout", "main")

    return source_bare, target_bare, work, c1, c2


def test_gitee_sync_writes_approved_main_branch_via_workflow_run(tmp_path: Path):
    step = _extract_step(GITEE_SYNC_WORKFLOW, "sync", "mirror-ref")
    source_bare, target_bare, _, c1, c2 = _setup_mirror_pair(tmp_path)
    run_cwd = tmp_path / "run"
    shim_dir = run_cwd / "bin"
    shim_dir.mkdir(parents=True)
    curl_log = _install_fake_curl_json(
        shim_dir,
        _make_ci_run_payload(head_sha=c2),
        jobs_payload=_make_ci_jobs_payload(head_sha=c2),
    )

    env = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="workflow_run",
        overrides={
            "WORKFLOW_RUN_ID": "1001",
            "WORKFLOW_RUN_NAME": "CI",
            "WORKFLOW_RUN_PATH": ".github/workflows/ci.yml",
            "WORKFLOW_RUN_STATUS": "completed",
            "WORKFLOW_RUN_CONCLUSION": "success",
            "WORKFLOW_RUN_EVENT": "push",
            "WORKFLOW_RUN_HEAD_BRANCH": "main",
            "WORKFLOW_RUN_HEAD_SHA": c2,
            "WORKFLOW_RUN_HEAD_REPO": REPO_FULL_NAME,
        },
    )
    result = _run_bash_script(step["run"], cwd=run_cwd, shim_dir=shim_dir, extra_env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    curl_calls = curl_log.read_text(encoding="utf-8")
    assert f"head_sha={c2}" in curl_calls
    assert "/actions/runs/1001/jobs" in curl_calls

    refs_after = _snapshot_bare_refs(target_bare)
    assert refs_after == {
        "refs/heads/main": c2,
        "refs/heads/preserve-only": c1,
    }


def test_gitee_sync_writes_approved_single_version_tag_lightweight_and_annotated(tmp_path: Path):
    step = _extract_step(GITEE_SYNC_WORKFLOW, "sync", "mirror-ref")
    source_bare, target_bare, work, c1, c2 = _setup_mirror_pair(tmp_path)

    # 轻量标签 v0.1.0 + 附注标签 v0.2.0 均指向已验提交 c2。
    _git(work, "tag", "v0.1.0", c2)
    _git(work, "push", "source", "refs/tags/v0.1.0:refs/tags/v0.1.0")
    _git(work, "tag", "-a", "v0.2.0", "-m", "release v0.2.0", c2)
    annotated_sha = _git(work, "rev-parse", "refs/tags/v0.2.0")
    assert annotated_sha != c2
    _git(work, "push", "source", "refs/tags/v0.2.0:refs/tags/v0.2.0")

    # 同步轻量标签 v0.1.0（push 触发）。
    case1 = tmp_path / "case1"
    shim1 = case1 / "bin"
    shim1.mkdir(parents=True)
    curl_log1 = _install_fake_curl_json(
        shim1,
        _make_ci_run_payload(head_sha=c2),
        jobs_payload=_make_ci_jobs_payload(head_sha=c2),
    )
    env1 = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="push",
        overrides={
            "GITHUB_REF": "refs/tags/v0.1.0",
            "GITHUB_SHA": c2,
            "GITHUB_EVENT_AFTER": c2,
        },
    )
    res1 = _run_bash_script(step["run"], cwd=case1, shim_dir=shim1, extra_env=env1)
    assert res1.returncode == 0, res1.stdout + res1.stderr
    assert f"head_sha={c2}" in curl_log1.read_text(encoding="utf-8")
    assert _snapshot_bare_refs(target_bare) == {
        "refs/heads/main": c1,
        "refs/heads/preserve-only": c1,
        "refs/tags/v0.1.0": c2,
    }

    # 同步附注标签 v0.2.0（push 触发，验证对解引用提交 c2 查验 CI 并推送标签对象）。
    case2 = tmp_path / "case2"
    shim2 = case2 / "bin"
    shim2.mkdir(parents=True)
    _install_fake_curl_json(
        shim2,
        _make_ci_run_payload(head_sha=c2),
        jobs_payload=_make_ci_jobs_payload(head_sha=c2),
    )
    env2 = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="push",
        overrides={
            "GITHUB_REF": "refs/tags/v0.2.0",
            "GITHUB_SHA": c2,
            "GITHUB_EVENT_AFTER": annotated_sha,
        },
    )
    res2 = _run_bash_script(step["run"], cwd=case2, shim_dir=shim2, extra_env=env2)
    assert res2.returncode == 0, res2.stdout + res2.stderr
    assert _snapshot_bare_refs(target_bare) == {
        "refs/heads/main": c1,
        "refs/heads/preserve-only": c1,
        "refs/tags/v0.1.0": c2,
        "refs/tags/v0.2.0": annotated_sha,
    }


def test_gitee_sync_writes_approved_ref_via_workflow_dispatch(tmp_path: Path):
    step = _extract_step(GITEE_SYNC_WORKFLOW, "sync", "mirror-ref")
    source_bare, target_bare, work, c1, c2 = _setup_mirror_pair(tmp_path)
    _git(work, "tag", "v0.3.0", c2)
    _git(work, "push", "source", "refs/tags/v0.3.0:refs/tags/v0.3.0")

    case_main = tmp_path / "dispatch-main"
    shim_main = case_main / "bin"
    shim_main.mkdir(parents=True)
    _install_fake_curl_json(
        shim_main,
        _make_ci_run_payload(head_sha=c2),
        jobs_payload=_make_ci_jobs_payload(head_sha=c2),
    )

    env_main = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="workflow_dispatch",
        overrides={"DISPATCH_REF": "main"},
    )
    res_main = _run_bash_script(step["run"], cwd=case_main, shim_dir=shim_main, extra_env=env_main)
    assert res_main.returncode == 0, res_main.stdout + res_main.stderr
    assert _snapshot_bare_refs(target_bare) == {
        "refs/heads/main": c2,
        "refs/heads/preserve-only": c1,
    }

    case_tag = tmp_path / "dispatch-tag"
    shim_tag = case_tag / "bin"
    shim_tag.mkdir(parents=True)
    _install_fake_curl_json(
        shim_tag,
        _make_ci_run_payload(head_sha=c2),
        jobs_payload=_make_ci_jobs_payload(head_sha=c2),
    )

    env_tag = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="workflow_dispatch",
        overrides={"DISPATCH_REF": "v0.3.0"},
    )
    res_tag = _run_bash_script(step["run"], cwd=case_tag, shim_dir=shim_tag, extra_env=env_tag)
    assert res_tag.returncode == 0, res_tag.stdout + res_tag.stderr
    assert _snapshot_bare_refs(target_bare) == {
        "refs/heads/main": c2,
        "refs/heads/preserve-only": c1,
        "refs/tags/v0.3.0": c2,
    }


@pytest.mark.parametrize(
    ("scenario", "runs_builder", "expected_ok"),
    [
        (
            "zero_runs",
            lambda _c1, _c2: {"total_count": 0, "workflow_runs": []},
            False,
        ),
        (
            "single_success",
            lambda _c1, c2: _make_ci_run_payload(head_sha=c2),
            True,
        ),
        (
            "duplicate_success",
            lambda _c1, c2: _make_ci_run_payload(
                head_sha=c2,
                extra_runs=[
                    {
                        "id": 1002,
                        "name": "CI",
                        "path": ".github/workflows/ci.yml",
                        "event": "push",
                        "head_branch": "main",
                        "head_sha": c2,
                        "status": "completed",
                        "conclusion": "success",
                        "head_repository": {"full_name": REPO_FULL_NAME},
                    }
                ],
            ),
            False,
        ),
        (
            "one_success_and_one_failure",
            lambda _c1, c2: _make_ci_run_payload(
                head_sha=c2,
                extra_runs=[
                    {
                        "id": 1002,
                        "name": "CI",
                        "path": ".github/workflows/ci.yml",
                        "event": "push",
                        "head_branch": "main",
                        "head_sha": c2,
                        "status": "completed",
                        "conclusion": "failure",
                        "head_repository": {"full_name": REPO_FULL_NAME},
                    }
                ],
            ),
            False,
        ),
        (
            "wrong_sha",
            lambda c1, _c2: _make_ci_run_payload(head_sha=c1),
            False,
        ),
    ],
)
def test_gitee_sync_requires_exactly_one_verified_ci_run_for_commit(
    tmp_path: Path,
    scenario: str,
    runs_builder: Any,
    expected_ok: bool,
):
    step = _extract_step(GITEE_SYNC_WORKFLOW, "sync", "mirror-ref")
    source_bare, target_bare, work, c1, c2 = _setup_mirror_pair(tmp_path)
    _git(work, "tag", "v0.1.0", c2)
    _git(work, "push", "source", "refs/tags/v0.1.0:refs/tags/v0.1.0")
    refs_before = _snapshot_bare_refs(target_bare)

    case_dir = tmp_path / scenario
    shim_dir = case_dir / "bin"
    shim_dir.mkdir(parents=True)
    _install_fake_curl_json(
        shim_dir,
        runs_builder(c1, c2),
        jobs_payload=_make_ci_jobs_payload(head_sha=c2),
    )

    env = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="push",
        overrides={
            "GITHUB_REF": "refs/tags/v0.1.0",
            "GITHUB_SHA": c2,
            "GITHUB_EVENT_AFTER": c2,
        },
    )
    result = _run_bash_script(step["run"], cwd=case_dir, shim_dir=shim_dir, extra_env=env)
    if expected_ok:
        assert result.returncode == 0, result.stdout + result.stderr
        assert _snapshot_bare_refs(target_bare) == {**refs_before, "refs/tags/v0.1.0": c2}
    else:
        assert result.returncode != 0, f"预期场景 {scenario} 失败，实际返回 0"
        assert _snapshot_bare_refs(target_bare) == refs_before


@pytest.mark.parametrize("event_name", ["workflow_run", "push", "workflow_dispatch"])
@pytest.mark.parametrize(
    ("job_scenario", "jobs_builder"),
    [
        (
            "secret_scan_in_progress",
            lambda _c1, c2: _make_ci_jobs_payload(
                head_sha=c2, secret_scan_status="in_progress", secret_scan_conclusion=None
            ),
        ),
        (
            "secret_scan_failed",
            lambda _c1, c2: _make_ci_jobs_payload(
                head_sha=c2, secret_scan_status="completed", secret_scan_conclusion="failure"
            ),
        ),
        (
            "secret_scan_cancelled",
            lambda _c1, c2: _make_ci_jobs_payload(
                head_sha=c2, secret_scan_status="completed", secret_scan_conclusion="cancelled"
            ),
        ),
        (
            "secret_scan_skipped",
            lambda _c1, c2: _make_ci_jobs_payload(
                head_sha=c2, secret_scan_status="completed", secret_scan_conclusion="skipped"
            ),
        ),
        (
            "secret_scan_missing",
            lambda _c1, c2: _make_ci_jobs_payload(head_sha=c2, include_secret_scan=False),
        ),
        (
            "secret_scan_wrong_sha",
            lambda c1, c2: _make_ci_jobs_payload(head_sha=c2, secret_scan_head_sha=c1),
        ),
        (
            "ci_gate_missing",
            lambda _c1, c2: _make_ci_jobs_payload(head_sha=c2, include_gate=False),
        ),
        (
            "ci_gate_skipped",
            lambda _c1, c2: _make_ci_jobs_payload(
                head_sha=c2, gate_status="completed", gate_conclusion="skipped"
            ),
        ),
    ],
)
def test_gitee_sync_all_entrypoints_require_complete_ci_gate_and_secret_scan_for_same_commit(
    tmp_path: Path,
    event_name: str,
    job_scenario: str,
    jobs_builder: Any,
):
    step = _extract_step(GITEE_SYNC_WORKFLOW, "sync", "mirror-ref")
    source_bare, target_bare, work, c1, c2 = _setup_mirror_pair(tmp_path)
    _git(work, "tag", "v0.1.0", c2)
    _git(work, "push", "source", "refs/tags/v0.1.0:refs/tags/v0.1.0")
    refs_before = _snapshot_bare_refs(target_bare)

    case_dir = tmp_path / f"{event_name}-{job_scenario}"
    shim_dir = case_dir / "bin"
    shim_dir.mkdir(parents=True)
    _install_fake_curl_json(
        shim_dir,
        _make_ci_run_payload(head_sha=c2),
        jobs_payload=jobs_builder(c1, c2),
    )

    if event_name == "workflow_run":
        overrides = {
            "WORKFLOW_RUN_ID": "1001",
            "WORKFLOW_RUN_NAME": "CI",
            "WORKFLOW_RUN_PATH": ".github/workflows/ci.yml",
            "WORKFLOW_RUN_STATUS": "completed",
            "WORKFLOW_RUN_CONCLUSION": "success",
            "WORKFLOW_RUN_EVENT": "push",
            "WORKFLOW_RUN_HEAD_BRANCH": "main",
            "WORKFLOW_RUN_HEAD_SHA": c2,
            "WORKFLOW_RUN_HEAD_REPO": REPO_FULL_NAME,
        }
    elif event_name == "push":
        overrides = {
            "GITHUB_REF": "refs/tags/v0.1.0",
            "GITHUB_SHA": c2,
            "GITHUB_EVENT_AFTER": c2,
        }
    else:
        overrides = {"DISPATCH_REF": "main"}

    env = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name=event_name,
        overrides=overrides,
    )
    result = _run_bash_script(step["run"], cwd=case_dir, shim_dir=shim_dir, extra_env=env)
    assert result.returncode != 0, f"预期 {event_name}/{job_scenario} 拒绝镜像，实际返回 0"
    assert _snapshot_bare_refs(target_bare) == refs_before


def test_gitee_sync_zero_write_when_ci_passed_for_different_commit(tmp_path: Path):
    step = _extract_step(GITEE_SYNC_WORKFLOW, "sync", "mirror-ref")
    source_bare, target_bare, work, c1, c2 = _setup_mirror_pair(tmp_path)
    _git(work, "tag", "v0.1.0", c2)
    _git(work, "push", "source", "refs/tags/v0.1.0:refs/tags/v0.1.0")
    refs_before = _snapshot_bare_refs(target_bare)

    case_dir = tmp_path / "different-commit"
    shim_dir = case_dir / "bin"
    shim_dir.mkdir(parents=True)
    # GitHub API 返回的是 c1 的成功运行，而非标签指向的 c2。
    _install_fake_curl_json(shim_dir, _make_ci_run_payload(head_sha=c1))

    env = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="push",
        overrides={
            "GITHUB_REF": "refs/tags/v0.1.0",
            "GITHUB_SHA": c2,
            "GITHUB_EVENT_AFTER": c2,
        },
    )
    result = _run_bash_script(step["run"], cwd=case_dir, shim_dir=shim_dir, extra_env=env)
    assert result.returncode != 0
    assert _snapshot_bare_refs(target_bare) == refs_before


@pytest.mark.parametrize(
    ("scenario", "payload_builder", "event_name", "extra_overrides"),
    [
        (
            "no_ci_run",
            lambda _sha: {"total_count": 0, "workflow_runs": []},
            "push",
            {"GITHUB_REF": "refs/tags/v0.1.0"},
        ),
        (
            "ci_failed",
            lambda sha: _make_ci_run_payload(head_sha=sha, conclusion="failure"),
            "push",
            {"GITHUB_REF": "refs/tags/v0.1.0"},
        ),
        (
            "ci_in_progress",
            lambda sha: _make_ci_run_payload(head_sha=sha, status="in_progress", conclusion=None),
            "push",
            {"GITHUB_REF": "refs/tags/v0.1.0"},
        ),
        (
            "ci_pr_event_only",
            lambda sha: _make_ci_run_payload(head_sha=sha, event="pull_request"),
            "push",
            {"GITHUB_REF": "refs/tags/v0.1.0"},
        ),
        (
            "ci_other_branch",
            lambda sha: _make_ci_run_payload(head_sha=sha, head_branch="dev"),
            "push",
            {"GITHUB_REF": "refs/tags/v0.1.0"},
        ),
        (
            "unapproved_dispatch_branch",
            lambda sha: _make_ci_run_payload(head_sha=sha),
            "workflow_dispatch",
            {"DISPATCH_REF": "unapproved-dev"},
        ),
        (
            "unapproved_tag_format",
            lambda sha: _make_ci_run_payload(head_sha=sha),
            "push",
            {"GITHUB_REF": "refs/tags/v0.1-beta"},
        ),
        (
            "workflow_run_in_progress",
            lambda sha: _make_ci_run_payload(head_sha=sha),
            "workflow_run",
            {
                "WORKFLOW_RUN_ID": "1001",
                "WORKFLOW_RUN_NAME": "CI",
                "WORKFLOW_RUN_PATH": ".github/workflows/ci.yml",
                "WORKFLOW_RUN_STATUS": "in_progress",
                "WORKFLOW_RUN_CONCLUSION": "success",
                "WORKFLOW_RUN_EVENT": "push",
                "WORKFLOW_RUN_HEAD_BRANCH": "main",
                "WORKFLOW_RUN_HEAD_REPO": REPO_FULL_NAME,
            },
        ),
        (
            "workflow_run_failed_conclusion",
            lambda sha: _make_ci_run_payload(head_sha=sha),
            "workflow_run",
            {
                "WORKFLOW_RUN_ID": "1001",
                "WORKFLOW_RUN_NAME": "CI",
                "WORKFLOW_RUN_PATH": ".github/workflows/ci.yml",
                "WORKFLOW_RUN_STATUS": "completed",
                "WORKFLOW_RUN_CONCLUSION": "failure",
                "WORKFLOW_RUN_EVENT": "push",
                "WORKFLOW_RUN_HEAD_BRANCH": "main",
                "WORKFLOW_RUN_HEAD_REPO": REPO_FULL_NAME,
            },
        ),
        (
            "workflow_run_duplicate_success",
            lambda sha: _make_ci_run_payload(
                head_sha=sha,
                extra_runs=[
                    {
                        "id": 1002,
                        "name": "CI",
                        "path": ".github/workflows/ci.yml",
                        "event": "push",
                        "head_branch": "main",
                        "head_sha": sha,
                        "status": "completed",
                        "conclusion": "success",
                        "head_repository": {"full_name": REPO_FULL_NAME},
                    }
                ],
            ),
            "workflow_run",
            {
                "WORKFLOW_RUN_ID": "1001",
                "WORKFLOW_RUN_NAME": "CI",
                "WORKFLOW_RUN_PATH": ".github/workflows/ci.yml",
                "WORKFLOW_RUN_STATUS": "completed",
                "WORKFLOW_RUN_CONCLUSION": "success",
                "WORKFLOW_RUN_EVENT": "push",
                "WORKFLOW_RUN_HEAD_BRANCH": "main",
                "WORKFLOW_RUN_HEAD_REPO": REPO_FULL_NAME,
            },
        ),
    ],
)
def test_gitee_sync_zero_write_when_unverified_or_unapproved(
    tmp_path: Path,
    scenario: str,
    payload_builder: Any,
    event_name: str,
    extra_overrides: dict[str, str],
):
    step = _extract_step(GITEE_SYNC_WORKFLOW, "sync", "mirror-ref")
    source_bare, target_bare, work, _, c2 = _setup_mirror_pair(tmp_path)
    _git(work, "tag", "v0.1.0", c2)
    _git(work, "push", "source", "refs/tags/v0.1.0:refs/tags/v0.1.0")
    refs_before = _snapshot_bare_refs(target_bare)

    case_dir = tmp_path / scenario
    shim_dir = case_dir / "bin"
    shim_dir.mkdir(parents=True)
    _install_fake_curl_json(
        shim_dir,
        payload_builder(c2),
        jobs_payload=_make_ci_jobs_payload(head_sha=c2),
    )

    overrides = dict(extra_overrides)
    if event_name == "push":
        overrides["GITHUB_SHA"] = c2
        overrides["GITHUB_EVENT_AFTER"] = c2
    elif event_name == "workflow_run":
        overrides["WORKFLOW_RUN_HEAD_SHA"] = c2

    env = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name=event_name,
        overrides=overrides,
    )
    result = _run_bash_script(step["run"], cwd=case_dir, shim_dir=shim_dir, extra_env=env)
    assert result.returncode != 0, f"预期未验/未批准场景 {scenario} 失败"
    assert _snapshot_bare_refs(target_bare) == refs_before


def test_gitee_sync_zero_write_on_concurrent_change(tmp_path: Path):
    step = _extract_step(GITEE_SYNC_WORKFLOW, "sync", "mirror-ref")
    source_bare, target_bare, work, c1, c2 = _setup_mirror_pair(tmp_path)
    c3 = _commit_file(work, "file.txt", "v3\n", "commit 3")
    refs_before = _snapshot_bare_refs(target_bare)

    # 场景 A：workflow_run 验过 c1，但源仓库 main 已推进到 c2。
    case_a = tmp_path / "concurrent-workflow-run"
    case_a.mkdir()
    env_a = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="workflow_run",
        overrides={
            "WORKFLOW_RUN_ID": "1001",
            "WORKFLOW_RUN_NAME": "CI",
            "WORKFLOW_RUN_PATH": ".github/workflows/ci.yml",
            "WORKFLOW_RUN_STATUS": "completed",
            "WORKFLOW_RUN_CONCLUSION": "success",
            "WORKFLOW_RUN_EVENT": "push",
            "WORKFLOW_RUN_HEAD_BRANCH": "main",
            "WORKFLOW_RUN_HEAD_SHA": c1,
            "WORKFLOW_RUN_HEAD_REPO": REPO_FULL_NAME,
        },
    )
    res_a = _run_bash_script(step["run"], cwd=case_a, shim_dir=case_a / "bin", extra_env=env_a)
    assert res_a.returncode != 0
    assert _snapshot_bare_refs(target_bare) == refs_before

    # 场景 B：workflow_dispatch 拉取到 c2 并调用 API 核验期间，源仓库 main 并发前进到 c3，
    # 推送前二次 ls-remote 复核必须拦截并零写入停止。
    case_b = tmp_path / "concurrent-before-push"
    shim_b = case_b / "bin"
    shim_b.mkdir(parents=True)
    work_posix = _to_posix_path(work)
    mutate_source = f'git -C "{work_posix}" push source {c3}:refs/heads/main >/dev/null 2>&1'
    _install_fake_curl_json(
        shim_b,
        _make_ci_run_payload(head_sha=c2),
        jobs_payload=_make_ci_jobs_payload(head_sha=c2),
        pre_hook_shell=mutate_source,
    )

    env_b = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="workflow_dispatch",
        overrides={"DISPATCH_REF": "main"},
    )
    res_b = _run_bash_script(step["run"], cwd=case_b, shim_dir=shim_b, extra_env=env_b)
    assert res_b.returncode != 0
    assert "Concurrent change detected before push" in res_b.stderr
    assert _snapshot_bare_refs(target_bare) == refs_before

    # 场景 C：push 标签事件触发时指向 c1，但源仓库同名标签已并发改指 c2，必须零写入停止。
    _git(work, "tag", "v0.1.0", c2)
    _git(work, "push", "source", "refs/tags/v0.1.0:refs/tags/v0.1.0")
    case_c = tmp_path / "concurrent-tag-push"
    shim_c = case_c / "bin"
    shim_c.mkdir(parents=True)
    _install_fake_curl_json(
        shim_c,
        _make_ci_run_payload(head_sha=c2),
        jobs_payload=_make_ci_jobs_payload(head_sha=c2),
    )
    env_c = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="push",
        overrides={
            "GITHUB_REF": "refs/tags/v0.1.0",
            "GITHUB_SHA": c1,
            "GITHUB_EVENT_AFTER": c1,
        },
    )
    res_c = _run_bash_script(step["run"], cwd=case_c, shim_dir=shim_c, extra_env=env_c)
    assert res_c.returncode != 0
    assert "Concurrent tag change detected" in res_c.stderr
    assert _snapshot_bare_refs(target_bare) == refs_before


def test_gitee_sync_zero_write_on_branch_and_tag_divergence(tmp_path: Path):
    step = _extract_step(GITEE_SYNC_WORKFLOW, "sync", "mirror-ref")
    source_bare, target_bare, work, c1, c2 = _setup_mirror_pair(tmp_path)

    # 在目标仓库制造分叉提交（非快进）与已存在的同名冲突标签。
    _git(work, "checkout", "-b", "gitee-diverged", c1)
    c_gitee = _commit_file(work, "diverged.txt", "target only\n", "diverged target commit")
    _git(work, "push", "target", f"{c_gitee}:refs/heads/main")
    _git(work, "push", "target", f"{c_gitee}:refs/tags/v0.1.0")
    _git(work, "checkout", "main")
    _git(work, "tag", "v0.1.0", c2)
    _git(work, "push", "source", "refs/tags/v0.1.0:refs/tags/v0.1.0")

    refs_before = _snapshot_bare_refs(target_bare)

    # 分支分叉：非快进推送必须失败，零写入。
    case_branch = tmp_path / "diverged-branch"
    shim_branch = case_branch / "bin"
    shim_branch.mkdir(parents=True)
    _install_fake_curl_json(
        shim_branch,
        _make_ci_run_payload(head_sha=c2),
        jobs_payload=_make_ci_jobs_payload(head_sha=c2),
    )
    env_branch = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="workflow_run",
        overrides={
            "WORKFLOW_RUN_ID": "1001",
            "WORKFLOW_RUN_NAME": "CI",
            "WORKFLOW_RUN_PATH": ".github/workflows/ci.yml",
            "WORKFLOW_RUN_STATUS": "completed",
            "WORKFLOW_RUN_CONCLUSION": "success",
            "WORKFLOW_RUN_EVENT": "push",
            "WORKFLOW_RUN_HEAD_BRANCH": "main",
            "WORKFLOW_RUN_HEAD_SHA": c2,
            "WORKFLOW_RUN_HEAD_REPO": REPO_FULL_NAME,
        },
    )
    res_branch = _run_bash_script(
        step["run"], cwd=case_branch, shim_dir=shim_branch, extra_env=env_branch
    )
    assert res_branch.returncode != 0
    assert _snapshot_bare_refs(target_bare) == refs_before

    # 同名标签指向不同提交：推送必须失败，零写入。
    case_tag = tmp_path / "diverged-tag"
    shim_tag = case_tag / "bin"
    shim_tag.mkdir(parents=True)
    _install_fake_curl_json(
        shim_tag,
        _make_ci_run_payload(head_sha=c2),
        jobs_payload=_make_ci_jobs_payload(head_sha=c2),
    )
    env_tag = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="push",
        overrides={
            "GITHUB_REF": "refs/tags/v0.1.0",
            "GITHUB_SHA": c2,
            "GITHUB_EVENT_AFTER": c2,
        },
    )
    res_tag = _run_bash_script(step["run"], cwd=case_tag, shim_dir=shim_tag, extra_env=env_tag)
    assert res_tag.returncode != 0
    assert _snapshot_bare_refs(target_bare) == refs_before


def test_gitee_sync_zero_write_when_ssh_key_missing(tmp_path: Path):
    step = _extract_step(GITEE_SYNC_WORKFLOW, "sync", "mirror-ref")
    source_bare, target_bare, _, _, c2 = _setup_mirror_pair(tmp_path)
    refs_before = _snapshot_bare_refs(target_bare)

    case_dir = tmp_path / "missing-key"
    case_dir.mkdir()
    env = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="workflow_run",
        mirror_enabled="true",
        ssh_key="",
        overrides={
            "WORKFLOW_RUN_ID": "1001",
            "WORKFLOW_RUN_NAME": "CI",
            "WORKFLOW_RUN_PATH": ".github/workflows/ci.yml",
            "WORKFLOW_RUN_STATUS": "completed",
            "WORKFLOW_RUN_CONCLUSION": "success",
            "WORKFLOW_RUN_EVENT": "push",
            "WORKFLOW_RUN_HEAD_BRANCH": "main",
            "WORKFLOW_RUN_HEAD_SHA": c2,
            "WORKFLOW_RUN_HEAD_REPO": REPO_FULL_NAME,
        },
    )
    result = _run_bash_script(step["run"], cwd=case_dir, shim_dir=case_dir / "bin", extra_env=env)
    assert result.returncode != 0
    assert "Missing GITEE_SSH_PRIVATE_KEY" in result.stderr
    assert _snapshot_bare_refs(target_bare) == refs_before


@pytest.mark.parametrize("disabled_value", ["", "false", "0", "TRUE"])
def test_gitee_sync_skips_with_zero_writes_when_switch_disabled(
    tmp_path: Path, disabled_value: str
):
    step = _extract_step(GITEE_SYNC_WORKFLOW, "sync", "mirror-ref")
    source_bare, target_bare, _, _, c2 = _setup_mirror_pair(tmp_path)
    refs_before = _snapshot_bare_refs(target_bare)

    case_dir = tmp_path / f"disabled-{disabled_value or 'empty'}"
    case_dir.mkdir()
    env = _base_gitee_sync_env(
        source_bare=source_bare,
        target_bare=target_bare,
        event_name="workflow_run",
        mirror_enabled=disabled_value,
        overrides={
            "WORKFLOW_RUN_ID": "1001",
            "WORKFLOW_RUN_NAME": "CI",
            "WORKFLOW_RUN_PATH": ".github/workflows/ci.yml",
            "WORKFLOW_RUN_STATUS": "completed",
            "WORKFLOW_RUN_CONCLUSION": "success",
            "WORKFLOW_RUN_EVENT": "push",
            "WORKFLOW_RUN_HEAD_BRANCH": "main",
            "WORKFLOW_RUN_HEAD_SHA": c2,
            "WORKFLOW_RUN_HEAD_REPO": REPO_FULL_NAME,
        },
    )
    result = _run_bash_script(step["run"], cwd=case_dir, shim_dir=case_dir / "bin", extra_env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _snapshot_bare_refs(target_bare) == refs_before

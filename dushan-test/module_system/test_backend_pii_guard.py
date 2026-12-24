"""后端源码与 SQL 种子个人信息防回退检查（离线）。"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "dushan-backend"

EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9][A-Za-z0-9._%+-]{0,63})@"
    r"([A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.[A-Za-z]{2,12})"
    r"(?![A-Za-z0-9._%+-])"
)
MOBILE_RE = re.compile(r"(?<![0-9A-Za-z_])(1[3-9]\d{9})(?![0-9A-Za-z_])")

PERSONAL_EMAIL_DOMAINS = frozenset(
    {
        "qq.com",
        "foxmail.com",
        "163.com",
        "126.com",
        "yeah.net",
        "gmail.com",
        "googlemail.com",
        "outlook.com",
        "hotmail.com",
        "live.com",
        "icloud.com",
        "me.com",
        "sina.com",
        "sina.cn",
        "sohu.com",
        "139.com",
        "189.cn",
        "aliyun.com",
        "yahoo.com",
        "proton.me",
        "protonmail.com",
    }
)

SYNTHETIC_MOBILE_ALLOWLIST = frozenset(
    {
        "13312341234",
        "13800000000",
        "13800138000",
        "13800138001",
        "13800138002",
        "15666666666",
        "15777777777",
        "18888888888",
    }
)


def _iter_backend_source_files(repo_root: Path = REPO_ROOT) -> list[Path]:
    resolved_root = repo_root.resolve()
    env = dict(os.environ)
    env["GIT_CEILING_DIRECTORIES"] = str(resolved_root.parent)
    result = subprocess.run(
        [
            "git",
            "ls-files",
            "-z",
            "--",
            ":(glob)dushan-backend/**/*.py",
            ":(glob)dushan-backend/**/*.sql",
        ],
        cwd=resolved_root,
        env=env,
        capture_output=True,
        check=True,
        timeout=30,
    )
    # 未暂存的删除仍在索引中，只扫描工作区实际存在的已跟踪文件。
    paths = (
        resolved_root / rel_path.decode("utf-8")
        for rel_path in result.stdout.split(b"\x00")
        if rel_path
    )
    return [path for path in paths if path.exists()]


def _find_personal_email_violations(repo_root: Path = REPO_ROOT) -> list[str]:
    backend_root = repo_root.resolve() / "dushan-backend"
    violations: list[str] = []
    for path in _iter_backend_source_files(repo_root):
        rel = path.relative_to(backend_root).as_posix()
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in EMAIL_RE.finditer(line):
                email = match.group(0).lower()
                domain = match.group(2).lower()
                if domain in PERSONAL_EMAIL_DOMAINS:
                    violations.append(f"{rel}:{lineno} (domain={domain}, len={len(email)})")
    return violations


def test_backend_has_no_personal_email_domains():
    """dushan-backend 下的 .py 与 .sql 不得包含常见个人邮箱域名。"""
    violations = _find_personal_email_violations()
    assert not violations, "发现个人邮箱域名残留:\n" + "\n".join(violations)


def test_backend_mobiles_only_use_synthetic_allowlist():
    """dushan-backend 下的 .py 与 .sql 中出现的手机号只允许白名单内的合成占位值。"""
    violations: list[str] = []
    for path in _iter_backend_source_files():
        rel = path.relative_to(BACKEND_ROOT).as_posix()
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in MOBILE_RE.finditer(line):
                mobile = match.group(1)
                if mobile not in SYNTHETIC_MOBILE_ALLOWLIST:
                    violations.append(f"{rel}:{lineno} (prefix={mobile[:3]}***, len={len(mobile)})")
    assert not violations, "发现白名单外的手机号:\n" + "\n".join(violations)


def _run_git(repo_root: Path, *args: str) -> None:
    resolved_root = repo_root.resolve()
    env = dict(os.environ)
    env["GIT_CEILING_DIRECTORIES"] = str(resolved_root.parent)
    env["GIT_TERMINAL_PROMPT"] = "0"
    subprocess.run(
        ["git", *args],
        cwd=resolved_root,
        env=env,
        capture_output=True,
        check=True,
        timeout=30,
    )


def test_guard_scans_only_tracked_backend_files(tmp_path: Path):
    """守卫只扫描 git 已跟踪的后端 .py 与 .sql，忽略未跟踪的 .venv 文件。"""
    repo_root = tmp_path / "repo"
    backend_root = repo_root / "dushan-backend"
    tracked_py = backend_root / "tracked_sample.py"
    tracked_sql = backend_root / "sql" / "init.sql"
    untracked_venv_py = backend_root / ".venv" / "Lib" / "site-packages" / "third_party.py"

    domain = "gmail.com"
    sample_email = f"sample@{domain}"
    content = f'CONTACT = "{sample_email}"\n'

    tracked_py.parent.mkdir(parents=True)
    tracked_py.write_text(content, encoding="utf-8")
    tracked_sql.parent.mkdir(parents=True)
    tracked_sql.write_text("SELECT 1;\n", encoding="utf-8")
    untracked_venv_py.parent.mkdir(parents=True)
    untracked_venv_py.write_text(content, encoding="utf-8")

    _run_git(repo_root, "init")
    _run_git(repo_root, "config", "user.name", "PII Guard Test")
    _run_git(repo_root, "config", "user.email", "guard-test@example.invalid")
    _run_git(repo_root, "add", "dushan-backend/tracked_sample.py", "dushan-backend/sql/init.sql")
    _run_git(repo_root, "-c", "commit.gpgsign=false", "commit", "--no-verify", "-m", "init")

    assert _iter_backend_source_files(repo_root) == [tracked_sql.resolve(), tracked_py.resolve()]
    assert _find_personal_email_violations(repo_root) == [
        f"tracked_sample.py:1 (domain={domain}, len={len(sample_email)})"
    ]
    tracked_sql.unlink()
    assert _iter_backend_source_files(repo_root) == [tracked_py.resolve()]


def test_iter_backend_source_files_fails_outside_git_repo(tmp_path: Path):
    """不在 git 仓库中运行时直接报错，不回退到目录递归扫描。"""
    non_git_root = tmp_path / "not_a_git_repo"
    sample = non_git_root / "dushan-backend" / "sample.py"
    sample.parent.mkdir(parents=True)
    sample.write_text("VALUE = 1\n", encoding="utf-8")

    with pytest.raises(subprocess.CalledProcessError):
        _iter_backend_source_files(non_git_root)

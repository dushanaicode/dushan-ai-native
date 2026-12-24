import os
from collections.abc import Mapping
from pathlib import Path

import pytest
import yaml

from fixtures.config_factory import ConfigFactory
from fixtures.http_route_coverage import HttpRouteCoverage
from fixtures.resource_ownership import ensure_within_controlled_temp
from fixtures.scanner_fixtures import module_package as module_package


def resolve_http_report_path(raw: str, *, repo_root: Path | None = None) -> Path:
    """校验 HTTP 覆盖率报告路径位于受控临时目录内，禁止写入仓库源码或外部目录。"""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("DUSHAN_HTTP_REPORT 显式设置时不能为空")
    resolved = ensure_within_controlled_temp(
        Path(raw.strip()), repo_root=repo_root, label="DUSHAN_HTTP_REPORT"
    )
    if resolved.exists() and resolved.is_dir():
        raise ValueError(f"DUSHAN_HTTP_REPORT 不能指向目录：{resolved}")
    return resolved


def pytest_sessionfinish(session, exitstatus):
    if "DUSHAN_HTTP_REPORT" not in os.environ:
        return
    report_path = resolve_http_report_path(os.environ["DUSHAN_HTTP_REPORT"])
    report_path.parent.mkdir(parents=True, exist_ok=True)
    HttpRouteCoverage.save(report_path)


@pytest.fixture
def config_dir(tmp_path: Path):
    """为每个测试生成一份临时配置。"""

    def create(base=None, *, dev=None, prod=None, local=None):
        values = ConfigFactory.values()
        values["server"]["name"] = "渡山测试服务"
        values["log"]["enable_file_overall"] = False
        if base is not None:
            if not isinstance(base, Mapping):
                raise TypeError(f"base 覆盖配置必须为映射或 None，实际为 {type(base).__name__}")
            ConfigFactory.merge(values, base)
        layers = {
            "application.yaml": values,
            "application-dev.yaml": dev,
            "application-prod.yaml": prod,
            "application-local.yaml": local,
        }
        for name, content in layers.items():
            path = tmp_path / name
            if content is not None:
                path.write_text(yaml.safe_dump(content, allow_unicode=True), encoding="utf-8")
            elif path.exists():
                path.unlink()
        return tmp_path

    return create

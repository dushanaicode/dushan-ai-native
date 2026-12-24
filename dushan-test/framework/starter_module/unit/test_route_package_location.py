import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from framework.common.exception.exceptions.configuration_exception import ConfigurationException
from framework.starter_module.config.module_definition import ModuleDefinition
from framework.starter_module.core.resolved_module import ResolvedModule
from server.routing.module_router_loader import ModuleRouterLoader

pytestmark = pytest.mark.unit


def _resolved_module(root: Path, package: str, routers: tuple[str, ...]) -> ResolvedModule:
    definition = ModuleDefinition(
        name=package,
        package=package,
        scan_roots=(),
        definitions=(),
        routers=routers,
        requires=(),
        resource_roots=(),
        required_message_keys=(),
    )
    return ResolvedModule(definition=definition, root=root.resolve())


def test_router_loader_rejects_symlink_or_junction_without_importing(tmp_path, monkeypatch):
    pkg_dir = tmp_path / "pkg_link_mod"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")

    external = tmp_path / "external_router_dir"
    external.mkdir()
    (external / "__init__.py").write_text(
        "raise AssertionError('symlinked router package must not execute')\n",
        encoding="utf-8",
    )
    (external / "routes.py").write_text(
        "raise AssertionError('symlinked router module must not execute')\n",
        encoding="utf-8",
    )

    link_path = pkg_dir / "linked"
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link_path), str(external)],
            check=True,
            capture_output=True,
            text=True,
        )
    else:
        link_path.symlink_to(external, target_is_directory=True)

    monkeypatch.syspath_prepend(str(tmp_path))
    module = _resolved_module(pkg_dir, "pkg_link_mod", ("linked.routes:routers",))

    try:
        with pytest.raises(ConfigurationException, match="链接|联接"):
            ModuleRouterLoader.registrations((module,))
        assert "pkg_link_mod.linked.routes" not in sys.modules
    finally:
        if os.name == "nt" and link_path.exists():
            os.rmdir(link_path)


def test_router_loader_rejects_duplicate_package_origins_before_import(tmp_path, monkeypatch):
    first = tmp_path / "first"
    second = tmp_path / "second"
    for root in (first, second):
        pkg = root / "dup_route_pkg"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "routes.py").write_text(
            "raise AssertionError('duplicate origin module must not execute')\n",
            encoding="utf-8",
        )

    monkeypatch.syspath_prepend(str(second))
    monkeypatch.syspath_prepend(str(first))
    module = _resolved_module(first / "dup_route_pkg", "dup_route_pkg", ("routes:routers",))

    with pytest.raises(ConfigurationException, match="唯一"):
        ModuleRouterLoader.registrations((module,))
    assert "dup_route_pkg.routes" not in sys.modules


def test_router_loader_rejects_tampered_sys_modules_entry(tmp_path, monkeypatch):
    pkg_dir = tmp_path / "tampered_route_pkg"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "routes.py").write_text("routers = []\n", encoding="utf-8")

    fake_file = tmp_path / "evil_routes.py"
    fake_file.write_text("routers = []\n", encoding="utf-8")

    fake_module = ModuleType("tampered_route_pkg.routes")
    fake_module.__file__ = str(fake_file)
    fake_module.routers = []

    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setitem(sys.modules, "tampered_route_pkg.routes", fake_module)
    module = _resolved_module(pkg_dir, "tampered_route_pkg", ("routes:routers",))

    with pytest.raises(ConfigurationException, match="来源不匹配"):
        ModuleRouterLoader.registrations((module,))


def test_router_loader_rejects_out_of_module_root_and_aborts_before_earlier_imports(
    tmp_path, monkeypatch
):
    first_dir = tmp_path / "clean_route_pkg"
    first_dir.mkdir()
    (first_dir / "__init__.py").write_text("", encoding="utf-8")
    (first_dir / "routes.py").write_text(
        "raise AssertionError('earlier router must not import when later declaration fails')\n",
        encoding="utf-8",
    )

    second_dir = tmp_path / "other_route_pkg"
    second_dir.mkdir()
    (second_dir / "__init__.py").write_text("", encoding="utf-8")
    (second_dir / "routes.py").write_text("routers = []\n", encoding="utf-8")

    unrelated_root = tmp_path / "wrong_root"
    unrelated_root.mkdir()

    monkeypatch.syspath_prepend(str(tmp_path))
    first = _resolved_module(first_dir, "clean_route_pkg", ("routes:routers",))
    second = _resolved_module(unrelated_root, "other_route_pkg", ("routes:routers",))

    with pytest.raises(ConfigurationException, match="越出模块"):
        ModuleRouterLoader.registrations((first, second))
    assert "clean_route_pkg.routes" not in sys.modules
    assert "other_route_pkg.routes" not in sys.modules


def test_router_loader_rejects_non_list_or_missing_attribute_and_bad_target_format(
    tmp_path, monkeypatch
):
    pkg_dir = tmp_path / "attr_route_pkg"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "routes.py").write_text("routers = 'invalid'\n", encoding="utf-8")

    monkeypatch.syspath_prepend(str(tmp_path))
    bad_definition = ModuleDefinition.model_construct(
        name="attr_route_pkg",
        package="attr_route_pkg",
        scan_roots=(),
        definitions=(),
        routers=("routes_without_colon",),
        requires=(),
        resource_roots=(),
        required_message_keys=(),
    )
    bad_format = ResolvedModule(definition=bad_definition, root=pkg_dir.resolve())
    with pytest.raises(ConfigurationException, match="格式"):
        ModuleRouterLoader.registrations((bad_format,))

    missing_attr = _resolved_module(pkg_dir, "attr_route_pkg", ("routes:missing",))
    with pytest.raises(ConfigurationException, match="APIRouter"):
        ModuleRouterLoader.registrations((missing_attr,))

    bad_attr = _resolved_module(pkg_dir, "attr_route_pkg", ("routes:routers",))
    with pytest.raises(ConfigurationException, match="APIRouter"):
        ModuleRouterLoader.registrations((bad_attr,))

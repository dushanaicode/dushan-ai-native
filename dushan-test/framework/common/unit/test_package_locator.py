import inspect
import sys

import pytest

from framework.common.exception.exceptions.configuration_exception import ConfigurationException
from framework.common.importing.package_locator import PackageLocateContext, PackageLocator

pytestmark = pytest.mark.unit


def _clear_modules(*prefixes: str) -> None:
    for name in tuple(sys.modules):
        if any(name == prefix or name.startswith(prefix + ".") for prefix in prefixes):
            del sys.modules[name]


def test_import_source_signature_does_not_accept_locate_context():
    """导入跨执行边界入口不接受定位缓存上下文参数。"""
    parameters = inspect.signature(PackageLocator.import_source).parameters
    assert list(parameters) == ["name", "expected"]


def test_locate_with_context_rejects_loaded_parent_aliased_to_leaf(tmp_path, monkeypatch):
    """枚举预定位缓存命中或填充时，仍按前缀名称核对已载入父包来源。"""
    top_package = "locator_ctx_parent_alias"
    root = tmp_path / top_package
    root.mkdir()
    (root / "__init__.py").write_text("", encoding="utf-8")
    leaf = root / "leaf.py"
    leaf.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])

    try:
        leaf_module = PackageLocator.import_source(f"{top_package}.leaf", leaf.resolve())
        context = PackageLocateContext()
        assert (
            PackageLocator.locate(top_package, package=True, context=context)
            == (root / "__init__.py").resolve()
        )

        sys.modules[top_package] = leaf_module
        with pytest.raises(ConfigurationException, match="模块来源不匹配"):
            PackageLocator.locate(f"{top_package}.leaf", context=context)
    finally:
        _clear_modules(top_package)


def test_validate_loaded_resolves_expected_even_when_file_matches_raw_symlink_string(
    tmp_path, monkeypatch
):
    """公开 validate_loaded 对未解析的符号链接预期路径仍执行真实解析校验。"""
    real_file = tmp_path / "real_mod.py"
    real_file.write_text("", encoding="utf-8")
    link_file = tmp_path / "link_mod.py"
    try:
        link_file.symlink_to(real_file)
    except OSError:
        pytest.skip("当前环境不允许创建文件符号链接")

    top_package = "locator_validate_symlink"
    root = tmp_path / top_package
    root.mkdir()
    (root / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])

    try:
        module = PackageLocator.import_source(top_package, (root / "__init__.py").resolve())
        monkeypatch.setattr(module, "__file__", str(link_file))
        monkeypatch.setattr(module.__spec__, "origin", str(link_file))
        with pytest.raises(ConfigurationException, match="模块来源不匹配"):
            PackageLocator.validate_loaded(module, top_package, link_file)
    finally:
        _clear_modules(top_package)


def test_import_source_rejects_top_level_duplicate_created_when_leaf_is_single_part(
    tmp_path, monkeypatch
):
    """单段顶层包在导入期间于既有搜索目录新增同名包时，跳过叶重复校验仍必须核实来源唯一。"""
    top_package = "locator_single_dup"
    primary_base = tmp_path / "primary"
    extra_base = tmp_path / "extra"
    pkg = primary_base / top_package
    pkg.mkdir(parents=True)
    extra_base.mkdir(parents=True)
    duplicate_dir = extra_base / top_package
    (pkg / "__init__.py").write_text(
        "import importlib\n"
        "from pathlib import Path\n"
        f"target = Path({str(duplicate_dir)!r})\n"
        "target.mkdir()\n"
        "(target / '__init__.py').write_text('', encoding='utf-8')\n"
        "importlib.invalidate_caches()\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "path", [str(primary_base), str(extra_base), *sys.path])
    try:
        with pytest.raises(ConfigurationException, match="包/模块来源必须唯一"):
            PackageLocator.import_source(top_package, (pkg / "__init__.py").resolve())
    finally:
        _clear_modules(top_package)

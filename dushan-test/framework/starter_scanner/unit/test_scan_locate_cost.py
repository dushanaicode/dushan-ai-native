import os
import subprocess
import sys
from importlib.machinery import PathFinder
from pathlib import Path

import pytest

from fixtures.config_factory import ConfigFactory
from framework.common.exception.exceptions.configuration_exception import ConfigurationException
from framework.common.importing.package_locator import PackageLocator
from framework.starter_scanner.config.scanner_config import ScannerConfig
from framework.starter_scanner.core.scan_root import ScanRoot
from framework.starter_scanner.core.scanner_engine import ScannerEngine
from framework.starter_scanner.definitions.constants.scanner_error_codes import ScannerErrorCodes
from framework.starter_scanner.exception.scanner_exception import ScannerException

pytestmark = pytest.mark.unit
COMPONENT = (
    "from framework.starter_scanner.decorators.scanner_decorator import scanner\n"
    "@scanner\n"
    "class Example:\n"
    "    pass\n"
)


def _engine(**overrides) -> ScannerEngine:
    return ScannerEngine(ConfigFactory.build(ScannerConfig, "scanner", **overrides))


def _clear_modules(*prefixes: str) -> None:
    for name in tuple(sys.modules):
        if any(name == prefix or name.startswith(prefix + ".") for prefix in prefixes):
            del sys.modules[name]


def _create_package_tree(
    base_dir: Path, top_package: str, subpackages: tuple[str, ...], modules_per_sub: int
) -> Path:
    root = base_dir / top_package
    root.mkdir(parents=True, exist_ok=True)
    (root / "__init__.py").write_text("", encoding="utf-8")
    for sub in subpackages:
        sub_dir = root / sub
        sub_dir.mkdir(parents=True, exist_ok=True)
        (sub_dir / "__init__.py").write_text("", encoding="utf-8")
        for index in range(modules_per_sub):
            (sub_dir / f"mod_{index:02d}.py").write_text(COMPONENT, encoding="utf-8")
    return root


def _record_find_spec_by_phase(
    monkeypatch,
) -> tuple[list[tuple[str, str, tuple[str, ...] | None]], list[str]]:
    calls: list[tuple[str, str, tuple[str, ...] | None]] = []
    phase = ["pre_import"]
    original_find_spec = PathFinder.find_spec
    original_import_source = PackageLocator.import_source

    def tracked_find_spec(cls, fullname, path=None, target=None):
        calls.append((phase[0], fullname, None if path is None else tuple(path)))
        return original_find_spec(fullname, path, target)

    def tracked_import_source(cls, name, expected):
        phase[0] = "import"
        return original_import_source(name, expected)

    monkeypatch.setattr(PathFinder, "find_spec", classmethod(tracked_find_spec))
    monkeypatch.setattr(PackageLocator, "import_source", classmethod(tracked_import_source))
    return calls, phase


def test_scan_reuses_top_level_location_only_before_import_and_not_across_scans(
    tmp_path, monkeypatch
):
    """枚举与预定位阶段复用顶层包定位且不跨扫描存活，导入阶段每次无缓存复核。"""
    top_package = "scan_locate_budget"
    subpackages = ("alpha", "beta", "gamma")
    modules_per_sub = 12  # 36 个叶模块 + 4 个 __init__.py = 40 个文件
    root = _create_package_tree(tmp_path, top_package, subpackages, modules_per_sub)
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    sys_path_len = len(sys.path)
    roots = (ScanRoot("budget", top_package, root),)

    try:
        calls, phase = _record_find_spec_by_phase(monkeypatch)
        first = _engine().scan(roots)
        file_count = 1 + len(subpackages) * (1 + modules_per_sub)
        assert len(first.files) == file_count
        assert len(first.definitions) == len(subpackages) * modules_per_sub

        # 枚举与预定位阶段（进入首个 import_source 前）只做 1 次完整 sys.path 遍历；
        # 每次跨模块执行边界的 import_source 在导入前后均无缓存核实，共 2 * file_count 次遍历。
        pre_import_top_calls = [
            path
            for stage, fullname, path in calls
            if stage == "pre_import" and fullname == top_package and path is not None
        ]
        import_top_calls = [
            path
            for stage, fullname, path in calls
            if stage == "import" and fullname == top_package and path is not None
        ]
        top_importlib_calls = [
            path for _, fullname, path in calls if fullname == top_package and path is None
        ]
        assert len(pre_import_top_calls) == sys_path_len
        assert len(import_top_calls) == 2 * file_count * sys_path_len
        assert len(top_importlib_calls) == 1

        # 第二次扫描不得复用前一次的枚举定位缓存，导入阶段同样逐次无缓存复核。
        calls.clear()
        phase[0] = "pre_import"
        second = _engine().scan(roots)
        assert len(second.definitions) == len(first.definitions)
        second_pre_import_top_calls = [
            path
            for stage, fullname, path in calls
            if stage == "pre_import" and fullname == top_package and path is not None
        ]
        second_import_top_calls = [
            path
            for stage, fullname, path in calls
            if stage == "import" and fullname == top_package and path is not None
        ]
        assert len(second_pre_import_top_calls) == sys_path_len
        assert len(second_import_top_calls) == 2 * file_count * sys_path_len
    finally:
        _clear_modules(top_package)


@pytest.mark.parametrize("target_package", ["scan_path_tamper.sub", "scan_path_tamper"])
def test_scan_rejects_parent_path_mutation_during_import(tmp_path, monkeypatch, target_package):
    """导入期间若模块改写直接父包或根包的 __path__，必须立即以现有错误中止扫描。"""
    top_package = "scan_path_tamper"
    root = tmp_path / top_package
    sub_dir = root / "sub"
    sub_dir.mkdir(parents=True)
    other_dir = tmp_path / "injected_dir"
    other_dir.mkdir()
    marker = tmp_path / "after_tamper.marker"

    (root / "__init__.py").write_text("", encoding="utf-8")
    (sub_dir / "__init__.py").write_text("", encoding="utf-8")
    (sub_dir / "a_mutator.py").write_text(
        f"import sys\nsys.modules[{target_package!r}].__path__.append({str(other_dir)!r})\n",
        encoding="utf-8",
    )
    (sub_dir / "b_after.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])

    try:
        with pytest.raises(ScannerException) as caught:
            _engine().scan((ScanRoot("tamper", top_package, root),))
        assert caught.value.error_code == ScannerErrorCodes.SCANNER_MODULE_IMPORT_ERROR
        assert isinstance(caught.value.__cause__, ConfigurationException)
        assert "父包搜索路径不匹配" in str(caught.value.__cause__)
        assert target_package in str(caught.value.__cause__)
        assert not marker.exists()
    finally:
        _clear_modules(top_package)


def test_scan_rejects_duplicate_top_level_package_inserted_into_sys_path_during_import(
    tmp_path, monkeypatch
):
    """导入期间若向 sys.path 插入同名顶层包导致来源不唯一，必须立即报错且不继续导入。"""
    top_package = "scan_syspath_collision"
    primary_base = tmp_path / "primary"
    shadow_base = tmp_path / "shadow"
    root = primary_base / top_package
    root.mkdir(parents=True)
    shadow_pkg = shadow_base / top_package
    shadow_pkg.mkdir(parents=True)
    marker = tmp_path / "after_collision.marker"

    (shadow_pkg / "__init__.py").write_text("", encoding="utf-8")
    (root / "__init__.py").write_text("", encoding="utf-8")
    (root / "a_insert.py").write_text(
        f"import sys\nsys.path.insert(0, {str(shadow_base)!r})\n",
        encoding="utf-8",
    )
    (root / "b_after.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "path", [str(primary_base), *sys.path])

    try:
        with pytest.raises(ScannerException) as caught:
            _engine().scan((ScanRoot("collision", top_package, root),))
        assert caught.value.error_code == ScannerErrorCodes.SCANNER_MODULE_IMPORT_ERROR
        assert isinstance(caught.value.__cause__, ConfigurationException)
        assert "包/模块来源必须唯一" in str(caught.value.__cause__)
        assert top_package in str(caught.value.__cause__)
        assert not marker.exists()
    finally:
        _clear_modules(top_package)


def test_scan_invalidates_top_level_cache_for_other_packages_when_sys_path_changes(
    tmp_path, monkeypatch
):
    """先导入的包改动 sys.path 引入另一个包的同名来源时，后续包必须重新遍历并拒收。"""
    first_pkg = "scan_multi_a"
    second_pkg = "scan_multi_b"
    primary_base = tmp_path / "primary"
    shadow_base = tmp_path / "shadow"
    first_root = primary_base / first_pkg
    second_root = primary_base / second_pkg
    shadow_second = shadow_base / second_pkg
    first_root.mkdir(parents=True)
    second_root.mkdir(parents=True)
    shadow_second.mkdir(parents=True)
    marker = tmp_path / "second_imported.marker"

    (shadow_second / "__init__.py").write_text("", encoding="utf-8")
    (first_root / "__init__.py").write_text("", encoding="utf-8")
    (first_root / "mutate.py").write_text(
        f"import sys\nsys.path.append({str(shadow_base)!r})\n",
        encoding="utf-8",
    )
    (second_root / "__init__.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "path", [str(primary_base), *sys.path])

    try:
        with pytest.raises(ScannerException) as caught:
            _engine().scan(
                (
                    ScanRoot("first", first_pkg, first_root),
                    ScanRoot("second", second_pkg, second_root),
                )
            )
        assert caught.value.error_code == ScannerErrorCodes.SCANNER_MODULE_IMPORT_ERROR
        assert isinstance(caught.value.__cause__, ConfigurationException)
        assert "包/模块来源必须唯一" in str(caught.value.__cause__)
        assert second_pkg in str(caught.value.__cause__)
        assert not marker.exists()
    finally:
        _clear_modules(first_pkg, second_pkg)


@pytest.mark.skipif(os.name != "nt", reason="验证 Windows 目录联接")
def test_scan_rejects_directory_junction_sources_without_importing(tmp_path, monkeypatch):
    """扫描根本身、子包根或包内子目录为目录联接时，均按现有安全错误拒绝且不执行目标代码。"""
    target = tmp_path / "junction_target"
    target.mkdir()
    marker = tmp_path / "junction.marker"
    (target / "__init__.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\n",
        encoding="utf-8",
    )
    (target / "mod.py").write_text(COMPONENT, encoding="utf-8")

    top_link = tmp_path / "scan_junction_top"
    parent_pkg = tmp_path / "scan_junction_parent"
    parent_pkg.mkdir()
    (parent_pkg / "__init__.py").write_text("", encoding="utf-8")
    child_link = parent_pkg / "linked"

    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(top_link), str(target)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(child_link), str(target)],
        check=True,
        capture_output=True,
    )
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])

    try:
        with pytest.raises(ConfigurationException, match="目录联接"):
            _engine().scan((ScanRoot("jtop", "scan_junction_top", top_link),))

        with pytest.raises(ConfigurationException, match="目录联接"):
            _engine().scan((ScanRoot("jsub", "scan_junction_parent.linked", child_link),))

        with pytest.raises(ScannerException, match="目录联接") as caught:
            _engine().scan((ScanRoot("jparent", "scan_junction_parent", parent_pkg),))
        assert caught.value.error_code == ScannerErrorCodes.SCANNER_SECURITY_ERROR

        assert not marker.exists()
        assert "scan_junction_top" not in sys.modules
        assert "scan_junction_parent.linked" not in sys.modules
    finally:
        _clear_modules("scan_junction_top", "scan_junction_parent")
        if child_link.exists():
            os.rmdir(child_link)
        if top_link.exists():
            os.rmdir(top_link)


@pytest.mark.parametrize("case", ["before_import", "during_import", "absolute"])
def test_search_directory_after_working_directory_change(tmp_path, monkeypatch, case):
    name = "scan_relative_plugins"
    first = tmp_path / "first"
    second = tmp_path / "second"
    plugins = first / "plugins"
    plugins.mkdir(parents=True)
    duplicate = second / "plugins" / name
    duplicate.mkdir(parents=True)
    (duplicate / "__init__.py").touch()
    marker = tmp_path / "next.marker"
    root = _create_package_tree(tmp_path, name, (), 0)
    (root / "a_change.py").write_text(f"import os\nos.chdir({str(second)!r})\n", encoding="utf-8")
    (root / "b_next.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\n", encoding="utf-8"
    )
    entry = str(plugins) if case == "absolute" else "plugins"
    monkeypatch.chdir(first)
    monkeypatch.setattr(sys, "path", [str(tmp_path), entry, *sys.path])
    monkeypatch.setitem(sys.path_importer_cache, entry, None)
    expected = (root / "__init__.py").resolve()
    assert PackageLocator.locate(name, package=True) == expected
    unrelated = str(tmp_path / "unrelated")
    monkeypatch.setitem(sys.path_importer_cache, unrelated, None)
    roots = (ScanRoot("relative", name, root),)

    try:
        if case == "before_import":
            monkeypatch.chdir(second)
            with pytest.raises(ConfigurationException, match=f"来源必须唯一: {name}，发现 2 处"):
                PackageLocator.import_source(name, expected)
            assert name not in sys.modules
        elif case == "during_import":
            with pytest.raises(ScannerException) as caught:
                _engine().scan(roots)
            assert caught.value.error_code == ScannerErrorCodes.SCANNER_MODULE_IMPORT_ERROR
            assert f"{name}.a_change" in str(caught.value)
            assert isinstance(caught.value.__cause__, ConfigurationException)
            assert f"来源必须唯一: {name}，发现 2 处" in str(caught.value.__cause__)
        else:
            _engine().scan(roots)
        assert Path.cwd() == second
        assert marker.exists() == (case == "absolute")
        assert unrelated in sys.path_importer_cache
    finally:
        _clear_modules(name)


@pytest.mark.parametrize("entry", ["absolute", "cwd", "missing"])
def test_import_rejects_duplicate_before_executing_package(tmp_path, monkeypatch, entry):
    top_package = "scan_before_import"
    root = tmp_path / top_package
    root.mkdir()
    marker = tmp_path / "executed.marker"
    source = f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
    init = root / "__init__.py"
    init.write_text(source, encoding="utf-8")
    extra = tmp_path / "extra"
    if entry != "missing":
        extra.mkdir()
    if entry == "cwd":
        monkeypatch.chdir(extra)
    search = "" if entry == "cwd" else str(extra)
    monkeypatch.setattr(sys, "path", [str(tmp_path), search, *sys.path])

    try:
        assert PackageLocator.locate(top_package, package=True) == init.resolve()
        before = extra.stat() if entry != "missing" else None
        duplicate = extra / top_package
        duplicate.mkdir(parents=True)
        (duplicate / "__init__.py").write_text(source, encoding="utf-8")
        if before is not None:
            os.utime(extra, ns=(before.st_atime_ns, before.st_mtime_ns))
            assert extra.stat().st_mtime_ns == before.st_mtime_ns
        with pytest.raises(ConfigurationException, match=f"来源必须唯一: {top_package}，发现 2 处"):
            PackageLocator.import_source(top_package, init.resolve())
        assert not marker.exists()
    finally:
        _clear_modules(top_package)


@pytest.mark.parametrize("via_scanner", [False, True], ids=["direct_import", "scanner_engine"])
@pytest.mark.parametrize(
    "scenario,expected_message",
    [
        ("parent_aliased_to_leaf", "模块来源不匹配"),
        ("shadow_package_in_parent", "模块来源不匹配"),
        ("duplicate_top_in_existing_search_dir", "包/模块来源必须唯一"),
    ],
)
def test_import_and_scan_reject_runtime_parent_alias_shadow_and_duplicate_sources(
    tmp_path, monkeypatch, via_scanner, scenario, expected_message
):
    """保持 sys.path 与工作目录不变时，导入期间篡改父包引用或新增遮蔽/同名包，双入口均拒绝。"""
    top_package = f"scan_recheck_{scenario}_{int(via_scanner)}"
    primary_base = tmp_path / "primary"
    extra_base = tmp_path / "extra"
    pkg = primary_base / top_package
    pkg.mkdir(parents=True)
    extra_base.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")

    leaf = pkg / "last.py"
    if scenario == "parent_aliased_to_leaf":
        leaf_source = "import sys\nsys.modules[__package__] = sys.modules[__name__]\n"
        expected_target = top_package
    else:
        if scenario == "shadow_package_in_parent":
            target = pkg / "last"
            expected_target = f"{top_package}.last"
        else:
            target = extra_base / top_package
            expected_target = top_package
        leaf_source = (
            "import os\n"
            "from pathlib import Path\n"
            f"target = Path({str(target)!r})\n"
            "before = target.parent.stat()\n"
            "target.mkdir()\n"
            "(target / '__init__.py').write_text('', encoding='utf-8')\n"
            "os.utime(target.parent, ns=(before.st_atime_ns, before.st_mtime_ns))\n"
        )
    leaf.write_text(leaf_source, encoding="utf-8")

    marker = tmp_path / "next.marker"
    (pkg / "next.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\n", encoding="utf-8"
    )
    before = extra_base.stat()
    monkeypatch.setattr(sys, "path", [str(primary_base), str(extra_base), *sys.path])
    try:
        if via_scanner:
            with pytest.raises(ScannerException) as caught:
                _engine().scan((ScanRoot("recheck", top_package, pkg),))
            assert caught.value.error_code == ScannerErrorCodes.SCANNER_MODULE_IMPORT_ERROR
            assert isinstance(caught.value.__cause__, ConfigurationException)
            assert f"{top_package}.last" in str(caught.value)
            assert not marker.exists()
            detail = str(caught.value.__cause__)
        else:
            PackageLocator.import_source(top_package, (pkg / "__init__.py").resolve())
            with pytest.raises(ConfigurationException) as caught_direct:
                PackageLocator.import_source(f"{top_package}.last", leaf.resolve())
            detail = str(caught_direct.value)
        assert expected_message in detail
        assert expected_target in detail
        if scenario == "duplicate_top_in_existing_search_dir":
            assert (extra_base / top_package / "__init__.py").is_file()
            assert extra_base.stat().st_mtime_ns == before.st_mtime_ns
            assert "发现 2 处" in detail
    finally:
        _clear_modules(top_package)


@pytest.mark.parametrize("aliased_ancestor", ["scan_nested_alias", "scan_nested_alias.sub"])
def test_scan_rejects_nested_ancestor_aliased_to_leaf_by_prefix_name(
    tmp_path, monkeypatch, aliased_ancestor
):
    """多层包链中任意父级在 sys.modules 中被指向叶模块本身时，扫描必须按前缀核对并拒绝。"""
    top_package = "scan_nested_alias"
    root = tmp_path / top_package
    sub_dir = root / "sub"
    sub_dir.mkdir(parents=True)
    (root / "__init__.py").write_text("", encoding="utf-8")
    (sub_dir / "__init__.py").write_text("", encoding="utf-8")
    (sub_dir / "leaf.py").write_text(
        f"import sys\nsys.modules[{aliased_ancestor!r}] = sys.modules[__name__]\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    try:
        with pytest.raises(ScannerException) as caught:
            _engine().scan((ScanRoot("nested", top_package, root),))
        assert caught.value.error_code == ScannerErrorCodes.SCANNER_MODULE_IMPORT_ERROR
        assert isinstance(caught.value.__cause__, ConfigurationException)
        detail = str(caught.value.__cause__)
        assert "模块来源不匹配" in detail
        assert aliased_ancestor in detail
    finally:
        _clear_modules(top_package)


def test_scan_rejects_sibling_shadow_package_created_by_earlier_module_before_importing_sibling(
    tmp_path, monkeypatch
):
    """前序模块为后续同级模块创建同名遮蔽包时，扫描在执行后续模块与遮蔽包前即无缓存发现并中止。"""
    top_package = "scan_sibling_shadow"
    root = tmp_path / top_package
    root.mkdir()
    marker = tmp_path / "sibling_executed.marker"
    shadow_marker = tmp_path / "shadow_executed.marker"
    shadow_dir = root / "b_target"
    shadow_init = f"from pathlib import Path\nPath({str(shadow_marker)!r}).touch()\n"
    (root / "__init__.py").write_text("", encoding="utf-8")
    (root / "a_creator.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        f"target = Path({str(shadow_dir)!r})\n"
        "before = target.parent.stat()\n"
        "target.mkdir()\n"
        f"(target / '__init__.py').write_text({shadow_init!r}, encoding='utf-8')\n"
        "os.utime(target.parent, ns=(before.st_atime_ns, before.st_mtime_ns))\n",
        encoding="utf-8",
    )
    (root / "b_target.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    try:
        with pytest.raises(ScannerException) as caught:
            _engine().scan((ScanRoot("sibling", top_package, root),))
        assert caught.value.error_code == ScannerErrorCodes.SCANNER_MODULE_IMPORT_ERROR
        assert isinstance(caught.value.__cause__, ConfigurationException)
        assert "导入来源不匹配" in str(caught.value.__cause__)
        assert f"{top_package}.b_target" in str(caught.value.__cause__)
        assert not marker.exists()
        assert not shadow_marker.exists()
    finally:
        _clear_modules(top_package)

import importlib
import keyword
import os
import sys
from collections.abc import Sequence
from importlib.machinery import FileFinder, PathFinder, SourceFileLoader
from pathlib import Path
from types import ModuleType

from framework.common.exception.exceptions.configuration_exception import ConfigurationException


class PackageLocateContext:
    """单次扫描枚举与预定位阶段复用的包定位缓存，随单次扫描创建、不跨越模块执行边界。"""

    __slots__ = ("top_level", "children", "resolved_paths")

    def __init__(self) -> None:
        self.top_level: dict[tuple[str, tuple[str, ...], str], Path] = {}
        self.children: dict[tuple[Path, str], Path] = {}
        self.resolved_paths: dict[str, Path] = {}


class PackageLocator:
    """在现有导入路径中定位普通 Python 源包，不为查找子包而执行父包。

    支持磁盘源码与已解包安装的 wheel，不修改 sys.path，不支持 namespace/zip 包。
    导入前检查已载入父包和候选文件，导入后再次核对；这不是任意 Python 的沙箱。
    """

    @staticmethod
    def is_valid_name(name: str) -> bool:
        """检查完整点分名称，排除 Python 关键字。"""
        return bool(name) and all(
            part.isidentifier() and not keyword.iskeyword(part) for part in name.split(".")
        )

    @classmethod
    def _find_unique_source(cls, prefix: str, search_paths: Sequence[str]) -> Path:
        origins: set[Path] = set()
        for entry in search_paths:
            key = os.getcwd() if entry == "" else entry
            finder = sys.path_importer_cache.get(key)
            if finder is None or not os.path.isabs(key):
                # 相对键的查找器绑定创建时的工作目录，原先不存在的路径也可能已出现。
                sys.path_importer_cache.pop(key, None)
            elif isinstance(finder, FileFinder):
                # FileFinder 按目录修改时间缓存条目，同一时间戳内也可能新增包或遮蔽模块。
                finder.invalidate_caches()
            spec = PathFinder.find_spec(prefix, [entry])
            if spec is None:
                continue
            # 正常包会遮蔽同名 namespace 目录；测试目录也可能贡献这种目录。
            if spec.loader is None and spec.origin is None:
                continue
            if not isinstance(spec.loader, SourceFileLoader) or spec.origin is None:
                raise ConfigurationException(msg=f"仅支持磁盘普通 Python 源包: {prefix}")
            source = Path(spec.origin)
            if source.is_symlink() or source.parent.is_symlink() or source.parent.is_junction():
                raise ConfigurationException(
                    msg=f"包/模块来源不允许链接或目录联接: {prefix} ({source})"
                )
            origins.add(source.resolve(strict=True))
        if len(origins) != 1:
            raise ConfigurationException(
                msg=f"包/模块来源必须唯一: {prefix}，发现 {len(origins)} 处: "
                + ", ".join(str(path) for path in sorted(origins))
            )
        return next(iter(origins))

    @classmethod
    def _locate(
        cls,
        name: str,
        *,
        package: bool,
        context: PackageLocateContext | None,
        verified_leaf: tuple[str, ModuleType, Path] | None,
    ) -> Path:
        if not cls.is_valid_name(name):
            raise ConfigurationException(msg=f"非法 Python 包/模块名称: {name}")
        sys_path_snapshot = tuple(sys.path)
        parts = name.split(".")

        top_name = parts[0]
        if context is not None:
            top_key = (top_name, sys_path_snapshot, os.getcwd())
            top_cached = top_key in context.top_level
            source = (
                context.top_level[top_key]
                if top_cached
                else cls._find_unique_source(top_name, sys_path_snapshot)
            )
        else:
            top_key = None
            top_cached = False
            source = cls._find_unique_source(top_name, sys_path_snapshot)
        needs_package = len(parts) > 1 or package
        if needs_package and source.name != "__init__.py":
            raise ConfigurationException(msg=f"必须是含 __init__.py 的普通包: {top_name}")
        if top_name in sys.modules:
            loaded = sys.modules[top_name]
            if not (
                verified_leaf is not None
                and verified_leaf[0] == top_name
                and loaded is verified_leaf[1]
                and source == verified_leaf[2]
            ):
                cls._validate_loaded(
                    loaded, top_name, source, context, expected_resolved=not top_cached
                )
        if context is not None and top_key is not None and not top_cached:
            context.top_level[top_key] = source
            context.resolved_paths[str(source)] = source
            if source.name == "__init__.py":
                context.resolved_paths[str(source.parent)] = source.parent

        if len(parts) == 1:
            return source

        parent = source.parent
        prefix = top_name
        last_index = len(parts) - 1
        for index in range(1, len(parts)):
            part = parts[index]
            prefix = f"{prefix}.{part}"
            if context is not None:
                child_key = (parent, part)
                child_cached = child_key in context.children
                source = (
                    context.children[child_key]
                    if child_cached
                    else cls._find_unique_source(prefix, (str(parent),))
                )
            else:
                child_key = None
                child_cached = False
                source = cls._find_unique_source(prefix, (str(parent),))
            needs_package = index < last_index or package
            if needs_package and source.name != "__init__.py":
                raise ConfigurationException(msg=f"必须是含 __init__.py 的普通包: {prefix}")
            if not source.is_relative_to(parent):
                raise ConfigurationException(msg=f"包/模块来源越出父包: {prefix} -> {source}")
            if prefix in sys.modules:
                loaded = sys.modules[prefix]
                if not (
                    verified_leaf is not None
                    and verified_leaf[0] == prefix
                    and loaded is verified_leaf[1]
                    and source == verified_leaf[2]
                ):
                    cls._validate_loaded(
                        loaded, prefix, source, context, expected_resolved=not child_cached
                    )
            if context is not None and child_key is not None and not child_cached:
                context.children[child_key] = source
                context.resolved_paths[str(source)] = source
                if source.name == "__init__.py":
                    context.resolved_paths[str(source.parent)] = source.parent
            if needs_package:
                parent = source.parent
        return source

    @classmethod
    def locate(
        cls,
        name: str,
        *,
        package: bool = False,
        context: PackageLocateContext | None = None,
    ) -> Path:
        """逐级定位唯一源码，拒绝同名多来源以及被改写的包搜索路径。"""
        return cls._locate(name, package=package, context=context, verified_leaf=None)

    @staticmethod
    def _resolve_path(raw: str | os.PathLike[str], context: PackageLocateContext | None) -> Path:
        if context is None or not isinstance(raw, str) or not os.path.isabs(raw):
            return Path(raw).resolve()
        if raw in context.resolved_paths:
            return context.resolved_paths[raw]
        resolved = Path(raw).resolve()
        context.resolved_paths[raw] = resolved
        return resolved

    @staticmethod
    def _validate_loaded(
        module: ModuleType,
        name: str,
        expected: Path,
        context: PackageLocateContext | None,
        *,
        expected_resolved: bool,
    ) -> None:
        if not isinstance(module, ModuleType):
            raise ConfigurationException(msg=f"模块缓存不是已加载模块: {name}")
        namespace = vars(module)
        spec = namespace.get("__spec__")
        file_origin = namespace.get("__file__")
        spec_origin = spec.origin if spec is not None else None
        if not isinstance(file_origin, str) or not isinstance(spec_origin, str):
            raise ConfigurationException(msg=f"模块来源不匹配: {name}，预期 {expected}")
        expected_str = str(expected) if expected_resolved else None
        if (expected_str is None or file_origin != expected_str) and (
            PackageLocator._resolve_path(file_origin, context) != expected
        ):
            raise ConfigurationException(msg=f"模块来源不匹配: {name}，预期 {expected}")
        if (
            spec_origin != file_origin
            and (expected_str is None or spec_origin != expected_str)
            and PackageLocator._resolve_path(spec_origin, context) != expected
        ):
            raise ConfigurationException(msg=f"模块来源不匹配: {name}，预期 {expected}")
        if expected.name == "__init__.py":
            paths = namespace.get("__path__")
            if paths is None:
                raise ConfigurationException(
                    msg=f"父包搜索路径不匹配: {name}，预期 {expected.parent}"
                )
            parent = expected.parent
            parent_str = str(parent) if expected_resolved else None
            if tuple(
                parent
                if (parent_str is not None and isinstance(path, str) and path == parent_str)
                else PackageLocator._resolve_path(path, context)
                for path in paths
            ) != (parent,):
                raise ConfigurationException(
                    msg=f"父包搜索路径不匹配: {name}，预期 {expected.parent}"
                )

    @staticmethod
    def validate_loaded(module: ModuleType, name: str, expected: Path) -> None:
        """__file__、spec.origin 与包搜索路径必须指向本次确定的精确位置。"""
        PackageLocator._validate_loaded(module, name, expected, None, expected_resolved=False)

    @classmethod
    def import_source(cls, name: str, expected: Path) -> ModuleType:
        """使用正常 import 身份与锁；不重新执行缓存模块或清空其他应用的缓存。"""
        if cls.locate(name) != expected:
            raise ConfigurationException(msg=f"导入来源不匹配: {name}，预期 {expected}")
        module = importlib.import_module(name)
        cls.validate_loaded(module, name, expected)
        # 导入过程可能修改父包、sys.modules 或磁盘包树，返回前不走缓存重新核实完整链。
        if (
            cls._locate(name, package=False, context=None, verified_leaf=(name, module, expected))
            != expected
        ):
            raise ConfigurationException(msg=f"导入后来源发生变化: {name}，预期 {expected}")
        return module

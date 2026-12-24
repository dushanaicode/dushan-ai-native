import ast
import importlib
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[4] / "dushan-backend"
_HOST_INIT_FAILURE_CODES = frozenset({0xC0000142, -1073741502})


@dataclass(frozen=True, slots=True)
class _HostInitFailure:
    executable: str
    returncode: int
    timestamp_utc: str
    first_node: str


_HOST_INIT_FAILURES: dict[str, _HostInitFailure] = {}
STARTER_PACKAGES = (
    "starter_auth",
    "starter_cache",
    "starter_captcha",
    "starter_config",
    "starter_data_permission",
    "starter_database",
    "starter_di",
    "starter_excel",
    "starter_i18n",
    "starter_ip",
    "starter_job",
    "starter_logging",
    "starter_module",
    "starter_monitor",
    "starter_mq",
    "starter_protection",
    "starter_scanner",
    "starter_security",
    "starter_web",
    "starter_websocket",
)
PUBLIC_MODULES = (
    "framework.common.schemas",
    "framework.common.schemas.request",
    "framework.common.contracts",
    "framework.common.enums",
    "framework.common.dates",
    "framework.common.validator",
    "framework.common.utils",
    "framework.common.page",
    "framework.common.exception",
    "framework.common.security",
    "framework.starter_auth.public",
    "framework.starter_cache.public",
    "framework.starter_captcha.public",
    "framework.starter_config.public",
    "framework.starter_data_permission.public",
    "framework.starter_database.public",
    "framework.starter_di.public",
    "framework.starter_excel.public",
    "framework.starter_i18n.public",
    "framework.starter_ip.public",
    "framework.starter_job.public",
    "framework.starter_logging.public",
    "framework.starter_monitor.public",
    "framework.starter_mq.public",
    "framework.starter_protection.public",
    "framework.starter_scanner.public",
    "framework.starter_security.public",
    "framework.starter_web.public",
    "framework.starter_websocket.public",
)
IMPLEMENTATIONS = tuple(
    ".".join(path.relative_to(BACKEND).with_suffix("").parts).removesuffix(".__init__")
    for package in ("framework/common",)
    + tuple(f"framework/{starter}" for starter in STARTER_PACKAGES)
    for path in sorted((BACKEND / package).rglob("*.py"))
    if "Temp" not in path.relative_to(BACKEND).parts
)
_IMPLEMENTATION_INDEX = {name: index for index, name in enumerate(IMPLEMENTATIONS)}
COLD_IMPORT = """
import importlib
import pathlib
import sys

backend_root = pathlib.Path(sys.argv[1]).resolve()

def reject_connections(event, args):
    if event == "socket.connect":
        raise AssertionError("Import must not open a connection")

sys.path.insert(0, str(backend_root))
sys.addaudithook(reject_connections)
for name in sys.argv[2:]:
    loaded = importlib.import_module(name)
    origin = loaded.__spec__.origin if loaded.__spec__ is not None else None
    if not origin or origin in {"built-in", "frozen"}:
        raise AssertionError(f"Imported module has no source origin: {name}")
    resolved = pathlib.Path(origin).resolve()
    if not resolved.is_relative_to(backend_root):
        raise AssertionError(
            f"Module {name} resolved outside tested backend root: {resolved} (expected under {backend_root})"
        )
"""


def _current_interpreter() -> str:
    assert sys.executable, "当前解释器路径为空"
    interpreter = os.path.abspath(sys.executable)
    assert Path(interpreter).is_file(), f"当前解释器路径无效：{interpreter}"
    return interpreter


def _build_subprocess_env(backend_root: Path) -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONPATH": str(backend_root.resolve()),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    }


def _is_host_init_failure(result: subprocess.CompletedProcess[str]) -> bool:
    return (
        result.returncode in _HOST_INIT_FAILURE_CODES
        and not result.stdout.strip()
        and not result.stderr.strip()
    )


def _run_cold_import_group(
    group: str,
    node_name: str,
    names: tuple[str, ...],
    *,
    script: str = COLD_IMPORT,
    remaining_count: int = 0,
    runner=subprocess.run,
    backend_root: Path = BACKEND,
    failures: dict[str, _HostInitFailure] | None = None,
) -> None:
    registry = _HOST_INIT_FAILURES if failures is None else failures
    if group in registry:
        recorded = registry[group]
        pytest.fail(
            f"宿主子进程初始化阻断已中止同组扇出：group={group} first_node={recorded.first_node} "
            f"executable={recorded.executable} returncode={recorded.returncode} (0xC0000142) "
            f"time={recorded.timestamp_utc} current_node={node_name} "
            f"unexecuted_after_current={remaining_count}"
        )
    interpreter = _current_interpreter()
    resolved_backend = backend_root.resolve()
    assert (resolved_backend / "framework").is_dir(), f"被测后端源码根无效：{resolved_backend}"
    result = runner(
        [interpreter, "-B", "-c", script, str(resolved_backend), *names],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_build_subprocess_env(resolved_backend),
        timeout=30,
    )
    if _is_host_init_failure(result):
        recorded = _HostInitFailure(
            executable=interpreter,
            returncode=result.returncode,
            timestamp_utc=datetime.now(UTC).isoformat(),
            first_node=node_name,
        )
        registry[group] = recorded
        pytest.fail(
            f"宿主子进程初始化失败：group={group} first_node={recorded.first_node} "
            f"executable={recorded.executable} returncode={recorded.returncode} (0xC0000142) "
            f"time={recorded.timestamp_utc} unexecuted_in_group={remaining_count}"
        )
    assert result.returncode == 0, (
        f"子进程导入失败 (executable={interpreter}, returncode={result.returncode}): "
        + result.stdout
        + result.stderr
    )


pytestmark = pytest.mark.unit


@pytest.mark.parametrize("name", IMPLEMENTATIONS)
def test_each_module_imports_first_in_a_fresh_process(name):
    """逐个从空模块缓存导入，暴露父包重导出造成的半初始化回环。"""
    remaining = len(IMPLEMENTATIONS) - 1 - _IMPLEMENTATION_INDEX[name]
    _run_cold_import_group("single_module_cold_import", name, (name,), remaining_count=remaining)


@pytest.mark.parametrize("name", PUBLIC_MODULES)
def test_public_exports_preserve_original_objects(name):
    """快捷入口只提供原对象，保持 DI 类型身份及定义模块归属。"""
    public = importlib.import_module(name)
    tree = ast.parse(Path(public.__file__).read_text(encoding="utf-8"))
    exports = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            source = importlib.import_module(node.module)
            exports.update(
                (alias.asname or alias.name, getattr(source, alias.name)) for alias in node.names
            )
    assert set(public.__all__) == exports.keys()
    for alias, original in exports.items():
        assert getattr(public, alias) is original


@pytest.mark.parametrize("public_first", [True, False])
def test_di_context_public_import_order_preserves_identity(public_first):
    public_name = "framework.starter_di.public"
    definition_name = "framework.starter_di.context.application_context"
    names = (public_name, definition_name) if public_first else (definition_name, public_name)
    check = (
        COLD_IMPORT
        + """
public = sys.modules['framework.starter_di.public']
definition = sys.modules['framework.starter_di.context.application_context']
assert public.ApplicationContext is definition.ApplicationContext
assert public.ApplicationContext.__module__ == definition.__name__
assert 'ApplicationContext' in public.__all__
assert 'get_bean' not in public.__all__
assert not hasattr(public, 'get_bean')
"""
    )
    _run_cold_import_group(
        "di_public_import_order",
        f"public_first={public_first}",
        names,
        script=check,
        remaining_count=1 if public_first else 0,
    )


def test_cache_public_keeps_original_scanner_and_dependency_contracts(module_package):
    """公共类型能用于真实模块注解，但组件登记仍要求原始定义模块。"""
    from fixtures.config_factory import ConfigFactory
    from framework.starter_cache import public
    from framework.starter_cache.core.cache_handler import CacheHandler
    from framework.starter_di.core.dependency_plan import DependencyPlan
    from framework.starter_scanner.config.scanner_config import ScannerConfig
    from framework.starter_scanner.core.component_collector import ComponentCollector
    from framework.starter_scanner.definitions.constants.scanner_error_codes import (
        ScannerErrorCodes,
    )
    from framework.starter_scanner.exception.scanner_exception import ScannerException

    collector = ComponentCollector(ConfigFactory.build(ScannerConfig, "scanner"))
    source = Path(public.__file__)
    assert collector.collect(public, "framework", source) == ()
    with pytest.raises(ScannerException) as failed:
        collector.definition(public.CacheHandler, public, "framework", source)
    assert failed.value.error_code is ScannerErrorCodes.SCANNER_MISSING_METADATA

    module_package(
        "public_cache_consumer",
        files={
            "consumer.py": (
                "from framework.starter_cache.public import CacheHandler\n"
                "from framework.starter_di.decorators.inject import Inject\n"
                "class Consumer:\n"
                "    cache: 'CacheHandler' = Inject()\n"
                "    def __init__(self, cache: 'CacheHandler'):\n"
                "        self.constructor_cache = cache\n"
            )
        },
    )
    consumer = importlib.import_module("public_cache_consumer.consumer").Consumer
    plan = DependencyPlan.build(consumer)
    assert plan.fields == (("cache", CacheHandler),)
    assert plan.keyword == (("cache", CacheHandler),)


@pytest.mark.parametrize("name", PUBLIC_MODULES[10:])
def test_starter_public_modules_collect_no_component_definitions(name):
    """public.py 的显式重导出不产生新的组件定义，也不被当作原始定义。"""
    from fixtures.config_factory import ConfigFactory
    from framework.starter_scanner.config.scanner_config import ScannerConfig
    from framework.starter_scanner.core.component_collector import ComponentCollector
    from framework.starter_scanner.definitions.constants.scanner_error_codes import (
        ScannerErrorCodes,
    )
    from framework.starter_scanner.exception.scanner_exception import ScannerException

    public = importlib.import_module(name)
    collector = ComponentCollector(ConfigFactory.build(ScannerConfig, "scanner"))
    source = Path(public.__file__)
    assert collector.collect(public, "framework", source) == ()
    for exported in public.__all__:
        value = getattr(public, exported)
        if isinstance(value, type):
            with pytest.raises(ScannerException) as failed:
                collector.definition(value, public, "framework", source)
            assert failed.value.error_code is ScannerErrorCodes.SCANNER_MISSING_METADATA


def test_starter_public_types_resolve_to_original_di_types(module_package):
    """字符串注解与 Inject() 字段经公共入口仍解析到原始定义类型。"""
    from framework.starter_database.public import SessionProvider as PublicSessionProvider
    from framework.starter_database.session.session_provider import SessionProvider
    from framework.starter_di.core.dependency_plan import DependencyPlan
    from framework.starter_di.public import Inject as PublicInject
    from framework.starter_mq.core.mq_service import MQService
    from framework.starter_mq.public import MQService as PublicMQService
    from framework.starter_security.core.security_service import SecurityService
    from framework.starter_security.public import SecurityService as PublicSecurityService

    module_package(
        "public_starter_consumer",
        files={
            "consumer.py": (
                "from framework.starter_database.public import SessionProvider\n"
                "from framework.starter_di.public import Inject\n"
                "from framework.starter_mq.public import MQService\n"
                "from framework.starter_security.public import SecurityService\n"
                "class Consumer:\n"
                "    sessions: 'SessionProvider' = Inject()\n"
                "    mq: 'MQService' = Inject()\n"
                "    def __init__(self, security: 'SecurityService'):\n"
                "        self.security = security\n"
            )
        },
    )
    consumer = importlib.import_module("public_starter_consumer.consumer").Consumer
    plan = DependencyPlan.build(consumer)
    assert PublicSessionProvider is SessionProvider
    assert PublicMQService is MQService
    assert PublicSecurityService is SecurityService
    assert PublicInject is not None
    assert plan.fields == (
        ("mq", MQService),
        ("sessions", SessionProvider),
    )
    assert plan.keyword == (("security", SecurityService),)


def test_mq_public_exports_distinct_retryable_non_acceptance():
    from framework.starter_mq import public as mq_public
    from framework.starter_mq.exception.message_not_accepted import MessageNotAccepted

    assert "MessageNotAccepted" in mq_public.__all__
    assert mq_public.MessageNotAccepted is MessageNotAccepted
    assert not issubclass(MessageNotAccepted, mq_public.MessageRejected)


def test_public_exports_include_ip_cache_database_symbols():
    """验证 IpSettings、CacheGenerationState、JsonArrayContains 均已通过对应 starter.public 导出。"""
    from framework.starter_cache import public as cache_public
    from framework.starter_cache.model.cache_generation_state import CacheGenerationState
    from framework.starter_database import public as database_public
    from framework.starter_database.model.json_array_contains import JsonArrayContains
    from framework.starter_ip import public as ip_public
    from framework.starter_ip.config.ip_settings import IpSettings

    assert "IpSettings" in ip_public.__all__
    assert ip_public.IpSettings is IpSettings
    assert "CacheGenerationState" in cache_public.__all__
    assert cache_public.CacheGenerationState is CacheGenerationState
    assert "JsonArrayContains" in database_public.__all__
    assert database_public.JsonArrayContains is JsonArrayContains


def test_cold_import_classifies_host_init_failure_and_stops_group_fanout():
    """宿主 DLL 初始化失败时按环境故障归类并阻断同组扇出，且不截断其他独立组。"""
    calls: list[list[str]] = []

    def fake_runner(args, **_kwargs):
        calls.append(args)
        if args[-1] == "framework.common.enums":
            return subprocess.CompletedProcess(
                args=args, returncode=0xC0000142, stdout="", stderr=""
            )
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    failures: dict[str, _HostInitFailure] = {}
    with pytest.raises(pytest.fail.Exception) as first_error:
        _run_cold_import_group(
            "probe_group",
            "framework.common.enums",
            ("framework.common.enums",),
            remaining_count=2,
            runner=fake_runner,
            failures=failures,
        )
    message = str(first_error.value)
    assert "宿主子进程初始化失败" in message
    assert "0xC0000142" in message
    assert "first_node=framework.common.enums" in message
    assert "unexecuted_in_group=2" in message
    assert len(calls) == 1

    with pytest.raises(pytest.fail.Exception) as fanout_blocked:
        _run_cold_import_group(
            "probe_group",
            "framework.common.dates",
            ("framework.common.dates",),
            remaining_count=1,
            runner=fake_runner,
            failures=failures,
        )
    assert "宿主子进程初始化阻断已中止同组扇出" in str(fanout_blocked.value)
    assert "first_node=framework.common.enums" in str(fanout_blocked.value)
    assert "unexecuted_after_current=1" in str(fanout_blocked.value)
    assert len(calls) == 1

    _run_cold_import_group(
        "independent_group",
        "framework.common.dates",
        ("framework.common.dates",),
        remaining_count=0,
        runner=fake_runner,
        failures=failures,
    )
    assert len(calls) == 2


def test_cold_import_keeps_ordinary_import_errors_individual():
    """普通导入异常继续逐项收集，不误判为宿主初始化故障，也不阻断后续节点。"""
    calls: list[list[str]] = []

    def fake_runner(args, **_kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(
            args=args,
            returncode=1,
            stdout="",
            stderr="ImportError: simulated circular import",
        )

    failures: dict[str, _HostInitFailure] = {}
    for index, module_name in enumerate(("framework.common.enums", "framework.common.dates")):
        with pytest.raises(AssertionError) as error:
            _run_cold_import_group(
                "ordinary_group",
                module_name,
                (module_name,),
                remaining_count=1 - index,
                runner=fake_runner,
                failures=failures,
            )
        assert "ImportError: simulated circular import" in str(error.value)
        assert "宿主子进程初始化失败" not in str(error.value)
    assert len(calls) == 2
    assert failures == {}


def test_cold_import_binds_tested_backend_root_despite_foreign_pythonpath(tmp_path, monkeypatch):
    """子进程忽略外部 PYTHONPATH 劫持并强制核验被导入模块位于被测后端源码根内。"""
    foreign_root = tmp_path / "foreign_backend"
    shadow_pkg = foreign_root / "framework" / "common" / "enums" / "__init__.py"
    shadow_pkg.parent.mkdir(parents=True)
    shadow_pkg.write_text("raise RuntimeError('foreign backend loaded')\n", encoding="utf-8")

    monkeypatch.setenv("PYTHONPATH", str(foreign_root))
    _run_cold_import_group(
        "source_root_binding",
        "framework.common.enums",
        ("framework.common.enums",),
        failures={},
    )

    other_root = tmp_path / "other_backend"
    (other_root / "framework").mkdir(parents=True)
    result = subprocess.run(
        [
            _current_interpreter(),
            "-B",
            "-c",
            COLD_IMPORT,
            str(other_root),
            "framework.common.enums",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**_build_subprocess_env(BACKEND), "PYTHONPATH": str(BACKEND.resolve())},
        timeout=30,
    )
    assert result.returncode != 0
    assert "resolved outside tested backend root" in result.stderr


def test_cold_import_preserves_symlink_interpreter_path(tmp_path, monkeypatch):
    """子进程解释器直接沿用当前虚拟环境入口路径，不解引用符号链接。"""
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

    def fake_runner(args, **_kwargs):
        seen_commands.append(args)
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    _run_cold_import_group(
        "symlink_venv",
        "framework.common.enums",
        ("framework.common.enums",),
        runner=fake_runner,
        failures={},
    )
    assert seen_commands[0][0] == os.path.abspath(str(venv_python))


def test_update_calls_preserve_unsubmitted_fields():
    """从更新入口跟踪本地函数、实例方法以及显式导入的转换函数。"""
    calls = {}
    forbidden = {}
    pending = []
    for path in BACKEND.glob("module_*/**/*.py"):
        source = path.read_text(encoding="utf-8")
        if "def " not in source:
            continue
        module = ".".join(path.relative_to(BACKEND).with_suffix("").parts)
        tree = ast.parse(source)
        imports = {
            item.asname if item.asname else item.name: f"{node.module}.{item.name}"
            for node in tree.body
            if isinstance(node, ast.ImportFrom)
            for item in node.names
        }
        for scope in [
            tree,
            *(node for node in tree.body if isinstance(node, ast.ClassDef)),
        ]:
            owner = module if scope is tree else f"{module}.{scope.name}"
            for fn in scope.body:
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                name = f"{owner}.{fn.name}"
                if fn.name.startswith(("update", "_update")):
                    pending.append(name)
                calls[name] = set()
                for call in ast.walk(fn):
                    if not isinstance(call, ast.Call):
                        continue
                    if any(
                        kw.arg == "exclude_unset"
                        and isinstance(kw.value, ast.Constant)
                        and kw.value.value is False
                        for kw in call.keywords
                    ):
                        forbidden[name] = f"{path.relative_to(BACKEND)}:{call.lineno} {fn.name}"
                    func = call.func
                    if isinstance(func, ast.Name):
                        calls[name].add(imports.get(func.id, f"{module}.{func.id}"))
                    elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                        base = func.value.id
                        target = (
                            owner
                            if base in {"self", "cls"}
                            else imports.get(base, f"{module}.{base}")
                        )
                        calls[name].add(f"{target}.{func.attr}")

    checked = set()
    while pending:
        name = pending.pop()
        if name in checked or name not in calls:
            continue
        checked.add(name)
        pending.extend(calls[name] - checked)
    violations = sorted(forbidden[name] for name in checked & forbidden.keys())
    assert not violations, (
        "更新接口没提交的字段必须保持原值，请去掉 exclude_unset=False\n" + "\n".join(violations)
    )

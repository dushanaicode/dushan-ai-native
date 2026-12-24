from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections.abc import Callable, Iterable, Mapping
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pymysql
from pymysql.constants import CLIENT, CR
from redis import Connection, ConnectionPool, Redis
from redis.asyncio import Redis as AsyncRedis
from redis.asyncio.retry import Retry as AsyncRetry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError, ResponseError
from redis.retry import Retry
from sqlalchemy.exc import SQLAlchemyError

REPO_ROOT = Path(__file__).resolve().parents[2]
MAX_DATABASE_NAME_LENGTH = 63
MAX_DATABASE_PREFIX_LENGTH = 31
TEST_BINDING_PATH = "/admin-api/__test_binding"
SUPPORTED_MULTIDB_DIALECTS = frozenset(
    {"mysql", "postgresql", "opengauss", "kingbase", "tidb", "oceanbase", "dm"}
)
_PREFIX_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_SUFFIX_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")
_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]{1,62}$")
_RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_POSIX_DRIVE_PATTERN = re.compile(r"^/(?:cygdrive/)?([A-Za-z])(/.*)?$")


class ResourceOwnershipError(RuntimeError):
    """在写库、清库或停服前无法证明目标资源归属本任务独占时抛出。"""


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    if os.name == "nt":
        file_attributes = info.st_file_attributes
        return bool(file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return False


def _ensure_no_reparse_in_path_or_ancestors(path: Path, *, label: str) -> None:
    """检查给定路径自身及其每一级祖先路径（不含驱动器根）均不得为符号链接或联接点。"""
    current = Path(os.path.abspath(path))
    chain: list[Path] = []
    while True:
        parent = current.parent
        if parent == current:
            break
        chain.append(current)
        current = parent
    for ancestor in reversed(chain):
        if _is_reparse_or_symlink(ancestor):
            raise ResourceOwnershipError(
                f"{label} 所在路径或祖先目录不得为符号链接或联接点：{ancestor}"
            )


def normalize_server_path(raw: str) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise ResourceOwnershipError("服务端目录路径必须为非空字符串")
    value = raw.strip()
    matched = _POSIX_DRIVE_PATTERN.match(value)
    if matched is not None:
        drive = matched.group(1).upper()
        rest = "/" if matched.group(2) is None else matched.group(2)
        value = f"{drive}:{rest}"
    return Path(os.path.realpath(value))


def ensure_within_directory(
    path: Path, root: Path, *, allow_equal: bool = False, label: str
) -> Path:
    if not str(path).strip():
        raise ResourceOwnershipError(f"{label} 路径不能为空")
    root_abs = Path(os.path.abspath(root))
    _ensure_no_reparse_in_path_or_ancestors(root_abs, label=f"{label} 受控根目录")
    real_root = Path(os.path.realpath(root_abs))
    candidate = path if path.is_absolute() else (root_abs / path)
    candidate_abs = Path(os.path.abspath(candidate))
    _ensure_no_reparse_in_path_or_ancestors(candidate_abs, label=label)
    real_path = Path(os.path.realpath(candidate_abs))
    if not real_path.is_relative_to(real_root):
        raise ResourceOwnershipError(f"{label} 越出允许目录 {real_root}：{real_path}")
    if not allow_equal and real_path == real_root:
        raise ResourceOwnershipError(f"{label} 必须是 {real_root} 下的专用子路径：{real_path}")
    return real_path


def _controlled_temp_anchors(resolved_repo: Path) -> list[tuple[Path, bool]]:
    anchors: list[tuple[Path, bool]] = [(resolved_repo / "Temp", False)]
    if resolved_repo.name.lower() == "work":
        parent_parts = [part.lower() for part in resolved_repo.parent.parts]
        if "temp" in parent_parts:
            anchors.append((resolved_repo.parent / "tmp", False))
    return anchors


def ensure_within_controlled_temp(
    path: Path,
    *,
    repo_root: Path | None = None,
    label: str,
) -> Path:
    """校验测试证据或临时输出路径严格落在受控临时根子目录内，拒绝异盘、根目录与符号链接越界。"""
    if not str(path).strip():
        raise ResourceOwnershipError(f"{label} 路径不能为空")
    raw_repo = REPO_ROOT if repo_root is None else Path(os.path.abspath(repo_root))
    _ensure_no_reparse_in_path_or_ancestors(raw_repo, label=f"{label} 仓库根目录")
    resolved_repo = Path(os.path.realpath(raw_repo))
    anchors = _controlled_temp_anchors(resolved_repo)
    candidate = path if path.is_absolute() else (Path(os.getcwd()) / path)
    candidate_abs = Path(os.path.abspath(candidate))
    for anchor, allow_equal in anchors:
        anchor_abs = Path(os.path.abspath(anchor))
        _ensure_no_reparse_in_path_or_ancestors(anchor_abs, label=f"{label} 受控根目录")
        real_anchor = Path(os.path.realpath(anchor_abs))
        real_candidate = Path(os.path.realpath(candidate_abs))
        if real_candidate.is_relative_to(real_anchor) or candidate_abs.is_relative_to(anchor_abs):
            return ensure_within_directory(
                candidate_abs, anchor_abs, allow_equal=allow_equal, label=label
            )
    allowed_desc = " 或 ".join(str(anchor) for anchor, _ in anchors)
    raise ResourceOwnershipError(
        f"{label} 越出受控临时根目录（允许：{allowed_desc}）：{candidate_abs}"
    )


def validate_database_prefix(prefix: str) -> str:
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("数据库名前缀必须为非空字符串")
    if len(prefix) > MAX_DATABASE_PREFIX_LENGTH:
        raise ValueError(
            f"数据库名前缀长度不能超过 {MAX_DATABASE_PREFIX_LENGTH} 字符，实际为 {len(prefix)}"
        )
    if _PREFIX_PATTERN.fullmatch(prefix) is None:
        raise ValueError(f"数据库名前缀包含非法字符或未以字母开头：{prefix!r}")
    return prefix


def build_isolated_database_name(
    default_prefix: str,
    *,
    env_var: str | None = "DUSHAN_TEST_DATABASE_PREFIX",
    suffix: str | None = None,
    dialect: str = "mysql",
) -> str:
    validated_default = validate_database_prefix(default_prefix)
    if env_var is not None and env_var in os.environ:
        prefix = validate_database_prefix(os.environ[env_var])
    else:
        prefix = validated_default
    token = uuid4().hex if suffix is None else suffix
    if not isinstance(token, str) or _SUFFIX_PATTERN.fullmatch(token) is None:
        raise ValueError(f"数据库名随机后缀非法：{token!r}")
    name = prefix + token
    if dialect == "dm":
        name = name.upper()
    if len(name) > MAX_DATABASE_NAME_LENGTH or _IDENTIFIER_PATTERN.fullmatch(name) is None:
        raise ValueError(f"生成的数据库名非法或超过 {MAX_DATABASE_NAME_LENGTH} 字符限制：{name!r}")
    return name


def quote_database_identifier(name: str, dialect: str = "mysql") -> str:
    if not isinstance(name, str) or _IDENTIFIER_PATTERN.fullmatch(name) is None:
        raise ValueError(f"非法的数据库标识符：{name!r}")
    if dialect in {"mysql", "tidb", "oceanbase"}:
        return f"`{name}`"
    if dialect in {"postgresql", "opengauss", "kingbase", "dm"}:
        return f'"{name}"'
    raise ValueError(f"不支持的数据库方言：{dialect!r}")


def _require_non_empty_str(mapping: Mapping[str, Any], key: str, *, source: str) -> str:
    if key not in mapping:
        raise ResourceOwnershipError(f"{source} 缺少必有字段：{key}")
    value = mapping[key]
    if not isinstance(value, str) or not value.strip():
        raise ResourceOwnershipError(f"{source} 字段 {key} 必须为非空字符串")
    return value.strip()


def _require_int_in_range(
    mapping: Mapping[str, Any], key: str, *, low: int, high: int, source: str
) -> int:
    if key not in mapping:
        raise ResourceOwnershipError(f"{source} 缺少必有字段：{key}")
    value = mapping[key]
    if isinstance(value, bool) or not isinstance(value, int) or not (low <= value <= high):
        raise ResourceOwnershipError(f"{source} 字段 {key} 必须为 {low}..{high} 之间的整数")
    return value


def _validate_allowed_redis_dbs(mapping: Mapping[str, Any], *, source: str) -> list[int]:
    if "allowed_redis_dbs" not in mapping:
        raise ResourceOwnershipError(f"{source} 缺少必有字段：allowed_redis_dbs")
    raw = mapping["allowed_redis_dbs"]
    if not isinstance(raw, list) or len(raw) == 0:
        raise ResourceOwnershipError(f"{source} 字段 allowed_redis_dbs 必须为非空整数列表")
    result: list[int] = []
    seen: set[int] = set()
    for item in raw:
        if isinstance(item, bool) or not isinstance(item, int) or not (0 <= item <= 15):
            raise ResourceOwnershipError(f"{source} 包含非法 Redis 库号：{item!r}")
        if item in seen:
            raise ResourceOwnershipError(f"{source} 包含重复 Redis 库号：{item}")
        seen.add(item)
        result.append(item)
    return result


def _read_manifest_json(
    raw_value: str,
    *,
    repo_root: Path | None,
    label: str,
) -> tuple[Path, Path, Any]:
    if not isinstance(raw_value, str) or not raw_value.strip():
        raise ResourceOwnershipError(f"{label}路径不能为空")
    resolved_repo = REPO_ROOT if repo_root is None else Path(os.path.realpath(repo_root))
    temp_root = resolved_repo / "Temp"
    if not temp_root.is_dir():
        raise ResourceOwnershipError(f"受控临时根目录不存在：{temp_root}")
    manifest_path = ensure_within_directory(
        Path(raw_value), temp_root, allow_equal=False, label=label
    )
    if not manifest_path.is_file():
        raise ResourceOwnershipError(f"{label}文件不存在：{manifest_path}")
    raw_text = manifest_path.read_text(encoding="utf-8-sig")
    if not raw_text.strip():
        raise ResourceOwnershipError(f"{label}文件为空：{manifest_path}")
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as error:
        raise ResourceOwnershipError(f"{label} JSON 无法解析：{manifest_path}") from error
    return temp_root, manifest_path, parsed


def load_system_resources(
    resource_value: str,
    *,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    temp_root, resource_path, parsed = _read_manifest_json(
        resource_value, repo_root=repo_root, label="资源清单"
    )
    if not isinstance(parsed, dict) or len(parsed) == 0:
        raise ResourceOwnershipError(f"资源清单必须为非空对象：{resource_path}")

    source = f"资源清单 {resource_path}"
    schema_version = _require_int_in_range(parsed, "schema_version", low=2, high=2, source=source)
    run_id = _require_non_empty_str(parsed, "run_id", source=source)
    if _RUN_ID_PATTERN.fullmatch(run_id) is None:
        raise ResourceOwnershipError(f"{source} 字段 run_id 格式非法：{run_id!r}")

    resource_root = ensure_within_directory(
        Path(_require_non_empty_str(parsed, "resource_root", source=source)),
        temp_root,
        allow_equal=False,
        label="resource_root",
    )
    if resource_path.parent != resource_root:
        raise ResourceOwnershipError(
            f"资源清单文件位置与声明的任务根不一致：{resource_path.parent} != {resource_root}"
        )

    lock_dir = ensure_within_directory(
        Path(_require_non_empty_str(parsed, "lock_dir", source=source)),
        resource_root,
        allow_equal=False,
        label="lock_dir",
    )
    mysql_bin = _require_non_empty_str(parsed, "mysql_bin", source=source)
    mysql_datadir = ensure_within_directory(
        Path(_require_non_empty_str(parsed, "mysql_datadir", source=source)),
        resource_root,
        allow_equal=False,
        label="mysql_datadir",
    )
    mysql_pid_file = ensure_within_directory(
        Path(_require_non_empty_str(parsed, "mysql_pid_file", source=source)),
        resource_root,
        allow_equal=False,
        label="mysql_pid_file",
    )
    mysql_port = _require_int_in_range(parsed, "mysql_port", low=1, high=65535, source=source)
    mysql_pid = _require_int_in_range(parsed, "mysql_pid", low=1, high=2**31 - 1, source=source)
    mysql_server_uuid = _require_non_empty_str(parsed, "mysql_server_uuid", source=source)

    redis_dir_raw = _require_non_empty_str(parsed, "redis_dir", source=source)
    redis_dir_resolved = ensure_within_directory(
        Path(_require_non_empty_str(parsed, "redis_dir_resolved", source=source)),
        resource_root,
        allow_equal=False,
        label="redis_dir_resolved",
    )
    normalized_redis_dir = normalize_server_path(redis_dir_raw)
    if normalized_redis_dir != redis_dir_resolved:
        raise ResourceOwnershipError(
            f"{source} 中 redis_dir 与 redis_dir_resolved 不一致："
            f"{normalized_redis_dir} != {redis_dir_resolved}"
        )
    redis_port = _require_int_in_range(parsed, "redis_port", low=1, high=65535, source=source)
    redis_pid = _require_int_in_range(parsed, "redis_pid", low=1, high=2**31 - 1, source=source)
    redis_server_pid = _require_int_in_range(
        parsed, "redis_server_pid", low=1, high=2**31 - 1, source=source
    )
    redis_run_id = _require_non_empty_str(parsed, "redis_run_id", source=source)
    allowed_redis_dbs = _validate_allowed_redis_dbs(parsed, source=source)

    validated = dict(parsed)
    validated.update(
        schema_version=schema_version,
        run_id=run_id,
        resource_root=str(resource_root),
        manifest_path=str(resource_path),
        lock_dir=str(lock_dir),
        mysql_bin=mysql_bin,
        mysql_datadir=str(mysql_datadir),
        mysql_pid_file=str(mysql_pid_file),
        mysql_port=mysql_port,
        mysql_pid=mysql_pid,
        mysql_server_uuid=mysql_server_uuid,
        redis_dir=redis_dir_raw,
        redis_dir_resolved=str(redis_dir_resolved),
        redis_port=redis_port,
        redis_pid=redis_pid,
        redis_server_pid=redis_server_pid,
        redis_run_id=redis_run_id,
        allowed_redis_dbs=allowed_redis_dbs,
    )
    return validated


def validate_database_owner(target: Mapping[str, Any]) -> None:
    """写入外部库必须同时声明工具生成的运行编号与预先登记的实例标识。"""
    for key in ("run_id", "instance_id"):
        if key not in target or not isinstance(target[key], str) or not target[key].strip():
            raise ValueError(f"外部数据库目标缺少非空 {key}")
    if _RUN_ID_PATTERN.fullmatch(target["run_id"]) is None:
        raise ValueError("外部数据库目标 run_id 格式非法")


def _verify_container_record(target: Mapping[str, Any]) -> None:
    root = Path(target["resource_root"])
    tracking = ensure_within_directory(
        root / "containers.json", root, allow_equal=False, label="容器跟踪清单"
    )
    if not tracking.is_file():
        raise ResourceOwnershipError("缺少容器跟踪清单")
    try:
        document = json.loads(tracking.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError:
        raise ResourceOwnershipError("容器跟踪清单 JSON 无法解析") from None
    scope = hashlib.sha256(str(root).lower().encode()).hexdigest()[:12]
    try:
        record = document["containers"][target["name"]]
        matches = (
            document["schema_version"] == 2
            and document["scope_id"] == scope == target["scope_id"]
            and document["resource_root"] == record["resource_root"] == str(root)
            and record["database"] == target["name"]
            and record["initialized"] is True
            and all(
                record[key] == target[key]
                for key in ("url", "run_id", "instance_id", "scope_id", "container_id")
            )
        )
    except (KeyError, TypeError):
        raise ResourceOwnershipError("容器跟踪清单结构不完整") from None
    if not matches:
        raise ResourceOwnershipError("容器跟踪记录与数据库目标不一致")


def load_multidb_targets(
    targets_path_value: str,
    *,
    repo_root: Path | None = None,
) -> list[dict[str, Any]]:
    temp_root, targets_path, parsed = _read_manifest_json(
        targets_path_value, repo_root=repo_root, label="多库目标清单"
    )
    if not isinstance(parsed, list) or len(parsed) == 0:
        raise ResourceOwnershipError(f"多库目标清单必须为非空列表：{targets_path}")

    seen_names: set[str] = set()
    validated_targets: list[dict[str, Any]] = []
    for index, row in enumerate(parsed):
        source = f"多库目标清单 #{index}"
        if not isinstance(row, dict):
            raise ResourceOwnershipError(f"{source} 必须为对象")
        name = _require_non_empty_str(row, "name", source=source)
        if name not in SUPPORTED_MULTIDB_DIALECTS:
            raise ResourceOwnershipError(f"{source} 不支持的数据库方言：{name!r}")
        if name in seen_names:
            raise ResourceOwnershipError(f"{source} 存在重复数据库目标：{name!r}")
        seen_names.add(name)
        url = _require_non_empty_str(row, "url", source=source)
        run_id = _require_non_empty_str(row, "run_id", source=source)
        resource_root = ensure_within_directory(
            Path(_require_non_empty_str(row, "resource_root", source=source)),
            temp_root,
            allow_equal=False,
            label=f"{source}.resource_root",
        )
        if targets_path.parent != resource_root:
            raise ResourceOwnershipError(
                f"{source} 清单目录与声明的 resource_root 不一致："
                f"{targets_path.parent} != {resource_root}"
            )
        container_id = _require_non_empty_str(row, "container_id", source=source)
        scope_id = _require_non_empty_str(row, "scope_id", source=source)
        validate_database_owner(row)
        _verify_container_record(row)
        validated_targets.append(
            {
                **row,
                "name": name,
                "url": url,
                "run_id": run_id,
                "resource_root": str(resource_root),
                "container_id": container_id,
                "scope_id": scope_id,
                "lock_dir": str(resource_root / "locks"),
            }
        )
    return validated_targets


def _owner_stamp(run_id: str, name: str) -> str:
    return hashlib.sha256(f"{run_id}:{name}".encode()).hexdigest()


def database_marker_sql(name: str, dialect: str, run_id: str) -> str:
    """仅在独占建库成功后，由同一条管理连接写入对象标记。"""
    quoted = quote_database_identifier(name, dialect)
    stamp = _owner_stamp(run_id, name)
    if dialect in {"postgresql", "opengauss", "kingbase"}:
        return f"COMMENT ON DATABASE {quoted} IS '{stamp}'"
    suffix = " FROM DUAL" if dialect == "dm" else ""
    return f"CREATE TABLE {quoted}.dushan_test_owner AS SELECT '{stamp}' AS owner_id{suffix}"


def schema_marker_sql(name: str, run_id: str) -> str:
    quoted = quote_database_identifier(name, "postgresql")
    return f"COMMENT ON SCHEMA {quoted} IS '{_owner_stamp(run_id, name)}'"


def verify_live_database(
    connection: Any,
    target: Mapping[str, Any],
    *,
    database: str,
    owned_name: str | None = None,
    schema: str | None = None,
    managed_mysql: bool = False,
) -> None:
    """在执行操作的 SQLAlchemy 连接上核对当前库、实例与运行标记。"""
    dialect = target["name"]
    if not database:
        raise ResourceOwnershipError("无法确定目标数据库或模式")
    validate_database_owner(target)
    container = "container_id" in target or "scope_id" in target
    if container:
        _verify_container_record(target)
    postgres = dialect in {"postgresql", "opengauss", "kingbase"}
    if postgres:
        identity = "SELECT system_identifier, current_database() FROM pg_control_system()"
    elif dialect == "dm":
        identity = "SELECT PERMANENT_MAGIC, USER FROM V$RLOG"
    else:
        identity = "SELECT @@server_uuid, DATABASE()"
    try:
        live = connection.exec_driver_sql(identity).one()
        if live[0] is None or str(live[0]) != target["instance_id"] or live[1] != database:
            raise ResourceOwnershipError("实际数据库实例或当前库与清单不一致")
        if owned_name != database or managed_mysql:
            keys = ["run_id", "instance_id"]
            if container:
                keys.extend(("container_id", "scope_id"))
            marker_table = "dushan_test_run"
            if schema is not None:
                marker_table = "public.dushan_test_run"
            elif managed_mysql:
                marker_table = "mysql.dushan_test_run"
            marker = connection.exec_driver_sql(
                f"SELECT {', '.join(keys)} FROM {marker_table}"
            ).one()
            if tuple(marker) != tuple(target[key] for key in keys):
                raise ResourceOwnershipError("数据库运行标记与清单不一致")
        if schema is not None:
            quote_database_identifier(schema, "postgresql")
            actual = connection.exec_driver_sql(
                "SELECT pg_catalog.obj_description(oid, 'pg_namespace') FROM pg_catalog.pg_namespace "
                f"WHERE nspname = '{schema}'"
            ).scalar_one()
            if actual != _owner_stamp(target["run_id"], schema):
                raise ResourceOwnershipError("待操作 schema 不属于本次运行")
        if owned_name is not None:
            quoted = quote_database_identifier(owned_name, dialect)
            if postgres:
                query = (
                    "SELECT shobj_description(oid, 'pg_database') FROM pg_database "
                    f"WHERE datname = '{owned_name}'"
                )
            else:
                query = f"SELECT owner_id FROM {quoted}.dushan_test_owner"
            actual = connection.exec_driver_sql(query).scalar_one()
            if actual != _owner_stamp(target["run_id"], owned_name):
                raise ResourceOwnershipError("待操作数据库不属于本次运行")
    except SQLAlchemyError:
        raise ResourceOwnershipError("无法核实数据库实例或运行标记") from None


def verify_database_checkout(
    connection: Any,
    target: Mapping[str, Any],
    *,
    database: str,
    owned_name: str | None = None,
    schema: str | None = None,
    managed_mysql: bool = False,
) -> None:
    # engine_connect 失败时调用方尚未拿到连接，由此处负责归还。
    with ExitStack() as pending:
        pending.callback(connection.close)
        verify_live_database(
            connection,
            target,
            database=database,
            owned_name=owned_name,
            schema=schema,
            managed_mysql=managed_mysql,
        )
        if schema is None:
            connection.rollback()
        else:
            quoted = quote_database_identifier(schema, "postgresql")
            connection.exec_driver_sql(f"SET search_path TO {quoted}")
            connection.commit()
        pending.pop_all()


def _driver_call(step: str, action: Callable, *args: Any, **kwargs: Any) -> Any:
    """在离开驱动异常处理块后报错，避免诊断带出驱动参数和原异常。"""
    __tracebackhide__ = True
    try:
        return action(*args, **kwargs)
    except pymysql.MySQLError as error:
        driver = "MySQL"
        code = "DRIVER_ERROR"
        if (
            step in {"create", "import", "drop"}
            and error.args
            and error.args[0]
            in (CR.CR_SERVER_GONE_ERROR, CR.CR_SERVER_LOST, CR.CR_SERVER_LOST_EXTENDED)
        ):
            code = "RESULT_UNKNOWN"
    except RedisError as error:
        driver = "Redis"
        code = "DRIVER_ERROR"
        if step == "flush" and not isinstance(error, ResponseError):
            code = "RESULT_UNKNOWN"
    raise ResourceOwnershipError(f"{driver} step={step} code={code}") from None


def _defer_cleanup(stack: ExitStack, step: str, action: Callable, *args: Any) -> None:
    # ExitStack 传入首次异常，包括用例本身抛出的异常。后续清理失败只附加受控说明。
    def release(_kind, primary, _traceback):
        try:
            _driver_call(step, action, *args)
        except ResourceOwnershipError as error:
            if primary is None:
                raise
            primary.add_note(f"cleanup step={step} code={type(error).__name__}")

    stack.push(release)


def verify_live_mysql(
    connection: Any,
    resources: Mapping[str, Any],
    *,
    owned_name: str | None = None,
    work_connection: bool = False,
    repo_root: Path | None = None,
) -> None:
    resolved_repo = REPO_ROOT if repo_root is None else Path(os.path.realpath(repo_root))
    temp_root = resolved_repo / "Temp"
    resource_root = ensure_within_directory(
        Path(resources["resource_root"]), temp_root, allow_equal=False, label="resource_root"
    )
    expected_datadir = ensure_within_directory(
        Path(resources["mysql_datadir"]), resource_root, allow_equal=False, label="mysql_datadir"
    )
    expected_pid_file = ensure_within_directory(
        Path(resources["mysql_pid_file"]), resource_root, allow_equal=False, label="mysql_pid_file"
    )
    expected_port = resources["mysql_port"]
    expected_uuid = resources["mysql_server_uuid"]

    def read_identity():
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT @@datadir, @@port, @@server_uuid, @@pid_file, run_id "
                "FROM mysql.dushan_test_run WHERE instance_id = @@server_uuid"
            )
            row = cursor.fetchone()
            if row is None or len(row) != 5 or cursor.fetchone() is not None:
                raise ResourceOwnershipError("无法唯一核实 MySQL 实例和运行标记")
            return row

    live_datadir_raw, live_port, live_uuid, live_pid_file_raw, run_id = _driver_call(
        "verify", read_identity
    )
    if run_id != resources["run_id"]:
        raise ResourceOwnershipError("实时 MySQL 运行标记与清单不符")
    live_datadir = normalize_server_path(str(live_datadir_raw))
    ensure_within_directory(
        live_datadir, resource_root, allow_equal=False, label="实时 MySQL datadir"
    )
    if live_datadir != expected_datadir:
        raise ResourceOwnershipError(
            f"实时 MySQL 数据目录与清单不符：{live_datadir} != {expected_datadir}"
        )
    if int(live_port) != expected_port:
        raise ResourceOwnershipError(f"实时 MySQL 端口与清单不符：{live_port} != {expected_port}")
    if not isinstance(live_uuid, str) or live_uuid.strip() != expected_uuid:
        raise ResourceOwnershipError(
            f"实时 MySQL 实例标识与清单不符（可能发生端口复用）：{live_uuid!r} != {expected_uuid!r}"
        )
    live_pid_file = normalize_server_path(str(live_pid_file_raw))
    if live_pid_file != expected_pid_file:
        raise ResourceOwnershipError(
            f"实时 MySQL PID 文件路径与清单不符：{live_pid_file} != {expected_pid_file}"
        )
    if owned_name is not None:
        quoted = quote_database_identifier(owned_name)

        def verify_marker():
            with connection.cursor() as cursor:
                cursor.execute(f"SELECT owner_id, DATABASE() FROM {quoted}.dushan_test_owner")
                marker = cursor.fetchone()
                if (
                    marker is None
                    or marker[0] != _owner_stamp(resources["run_id"], owned_name)
                    or cursor.fetchone() is not None
                ):
                    raise ResourceOwnershipError("MySQL 库运行标记不匹配")
                if work_connection and marker[1] != owned_name:
                    raise ResourceOwnershipError("MySQL 工作连接当前库不匹配")

        _driver_call("marker", verify_marker)


def _expected_redis_directory(
    resources: Mapping[str, Any], db: int, repo_root: Path | None
) -> Path:
    if isinstance(db, bool) or not isinstance(db, int):
        raise ResourceOwnershipError(f"Redis 逻辑库号必须为整数：{db!r}")
    allowed_dbs = resources["allowed_redis_dbs"]
    if db not in allowed_dbs:
        raise ResourceOwnershipError(f"Redis 逻辑库 {db} 不在许可列表 {allowed_dbs} 中")

    resolved_repo = REPO_ROOT if repo_root is None else Path(os.path.realpath(repo_root))
    temp_root = resolved_repo / "Temp"
    resource_root = ensure_within_directory(
        Path(resources["resource_root"]), temp_root, allow_equal=False, label="resource_root"
    )
    return ensure_within_directory(
        Path(resources["redis_dir_resolved"]),
        resource_root,
        allow_equal=False,
        label="redis_dir_resolved",
    )


def _verify_redis_directory(reply: Any, resources: Mapping[str, Any], expected: Path) -> None:
    __tracebackhide__ = True
    if not isinstance(reply, Mapping) or "dir" not in reply:
        raise ResourceOwnershipError("Redis CONFIG GET dir 未返回目录信息")
    if reply["dir"] != resources["redis_dir"]:
        raise ResourceOwnershipError("实时 Redis 目录与清单不符")
    live_dir = normalize_server_path(reply["dir"])
    ensure_within_directory(
        live_dir, Path(resources["resource_root"]), allow_equal=False, label="实时 Redis 目录"
    )
    if live_dir != expected:
        raise ResourceOwnershipError("实时 Redis 解析目录与清单不符")


def _verify_redis_info(info: Any, resources: Mapping[str, Any]) -> None:
    __tracebackhide__ = True
    if not isinstance(info, Mapping):
        raise ResourceOwnershipError("Redis INFO server 未返回有效映射")
    for field in ("run_id", "process_id", "tcp_port"):
        if field not in info:
            raise ResourceOwnershipError(f"Redis INFO server 缺少字段：{field}")
    if str(info["run_id"]).strip() != resources["redis_run_id"]:
        raise ResourceOwnershipError("实时 Redis run_id 与清单不符（可能发生端口复用）")
    if str(info["process_id"]) != str(resources["redis_server_pid"]):
        raise ResourceOwnershipError("实时 Redis 服务端 PID 与清单不符")
    if str(info["tcp_port"]) != str(resources["redis_port"]):
        raise ResourceOwnershipError("实时 Redis 端口与清单不符")


def verify_live_redis(
    client: Any,
    resources: Mapping[str, Any],
    *,
    db: int,
    repo_root: Path | None = None,
) -> None:
    expected = _expected_redis_directory(resources, db, repo_root)
    _verify_redis_directory(_driver_call("verify", client.config_get, "dir"), resources, expected)
    _verify_redis_info(_driver_call("verify", client.info, "server"), resources)


if os.name == "nt":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
    _GENERIC_READ = 0x80000000
    _GENERIC_WRITE = 0x40000000
    _FILE_SHARE_READ = 0x00000001
    _OPEN_ALWAYS = 4
    _FILE_ATTRIBUTE_NORMAL = 0x00000080

    _kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _kernel32.CreateFileW.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL


class ExclusiveResourceLock:
    """基于操作系统文件共享锁的资源独占句柄，支持操作前复验锁是否仍被本句柄持有。"""

    def __init__(
        self,
        lock_path: Path,
        *,
        resource_root: Path,
        run_id: str,
        purpose: str,
    ) -> None:
        self.resource_root = Path(os.path.realpath(resource_root))
        self.lock_path = ensure_within_directory(
            lock_path, self.resource_root, allow_equal=False, label="资源锁文件"
        )
        self.run_id = run_id
        self.purpose = purpose
        self.lock_token = uuid4().hex
        self.pid = os.getpid()
        self._fd: int | None = None
        self._identity: tuple[int, int] | None = None
        self._closed = True

    @staticmethod
    def _open_exclusive(path: Path) -> int:
        if os.name == "nt":
            handle = _kernel32.CreateFileW(
                str(path),
                _GENERIC_READ | _GENERIC_WRITE,
                _FILE_SHARE_READ,
                None,
                _OPEN_ALWAYS,
                _FILE_ATTRIBUTE_NORMAL,
                None,
            )
            if handle == _INVALID_HANDLE_VALUE:
                error_code = ctypes.get_last_error()
                raise ResourceOwnershipError(f"无法获取独占锁 {path}（WinError {error_code}）")
            try:
                fd = msvcrt.open_osfhandle(handle, os.O_RDWR)
            except OSError as error:
                _kernel32.CloseHandle(handle)
                raise ResourceOwnershipError(f"打开独占锁描述符失败：{path}") from error
        else:
            import fcntl

            fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                os.close(fd)
                raise ResourceOwnershipError(f"无法获取独占锁 {path}") from error
        return fd

    def _check_published_run(self) -> None:
        manifest = ensure_within_directory(
            self.resource_root / "resources.json",
            self.resource_root,
            allow_equal=False,
            label="运行清单",
        )
        try:
            record = json.loads(manifest.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            raise ResourceOwnershipError("运行清单不存在或无法读取") from None

        # 多库可以分批启动，其他库保留的运行号不能证明本库仍在用。
        dialect = self.lock_path.stem.rsplit("-", 1)[-1]
        if isinstance(record, list):
            matches = [
                row
                for row in record
                if isinstance(row, dict) and "name" in row and row["name"] == dialect
            ]
            if len(matches) != 1:
                raise ResourceOwnershipError("运行清单未唯一登记所请求的数据库")
            record = matches[0]
        elif dialect in SUPPORTED_MULTIDB_DIALECTS and dialect != "mysql":
            raise ResourceOwnershipError("运行清单类型与使用锁不一致")
        if (
            not isinstance(record, dict)
            or "run_id" not in record
            or record["run_id"] != self.run_id
            or "resource_root" not in record
            or not isinstance(record["resource_root"], str)
            or Path(record["resource_root"]) != self.resource_root
        ):
            raise ResourceOwnershipError("运行清单与使用锁的运行号或资源根目录不一致")

    def acquire(self) -> ExclusiveResourceLock:
        if not self._closed:
            return self
        if (
            self.lock_path.parent != self.resource_root / "locks"
            or self.lock_path.suffix != ".lock"
        ):
            raise ResourceOwnershipError("使用锁必须位于资源目录的 locks/*.lock")
        lifecycle = ensure_within_directory(
            self.resource_root / "lifecycle.lock",
            self.resource_root,
            allow_equal=False,
            label="生命周期锁",
        )
        fd = self._open_exclusive(lifecycle)
        try:
            self._check_published_run()
            self._register_usage()
        finally:
            os.close(fd)
        return self

    def _register_usage(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        ensure_within_directory(
            self.lock_path, self.resource_root, allow_equal=False, label="资源锁文件"
        )
        payload = (
            json.dumps(
                {
                    "lock_token": self.lock_token,
                    "run_id": self.run_id,
                    "resource_root": str(self.resource_root),
                    "purpose": self.purpose,
                    "pid": self.pid,
                    "acquired_at_utc": datetime.now(UTC).isoformat(),
                },
                ensure_ascii=False,
            )
            + "\n"
        ).encode("utf-8")

        fd = self._open_exclusive(self.lock_path)
        try:
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            view = memoryview(payload)
            while view:
                written = os.write(fd, view)
                if written <= 0:
                    raise OSError("独占锁元数据写入字节数为 0")
                view = view[written:]
            os.fsync(fd)
            st = os.fstat(fd)
        except OSError as error:
            os.close(fd)
            raise ResourceOwnershipError(f"写入独占锁元数据失败：{self.lock_path}") from error
        self._fd = fd
        self._identity = (st.st_dev, st.st_ino)
        self._closed = False

    def assert_held(self) -> None:
        if self._closed or self._fd is None or self._identity is None:
            raise ResourceOwnershipError(f"独占锁未持有或已释放：{self.lock_path}")
        if not self.lock_path.is_file() or _is_reparse_or_symlink(self.lock_path):
            raise ResourceOwnershipError(f"独占锁文件已消失或变成非法链接：{self.lock_path}")
        try:
            st = os.stat(self.lock_path)
        except OSError as error:
            raise ResourceOwnershipError(f"读取独占锁状态失败：{self.lock_path}") from error
        if (st.st_dev, st.st_ino) != self._identity:
            raise ResourceOwnershipError(f"独占锁文件已被替换，锁已失效：{self.lock_path}")

        try:
            metadata = json.loads(self.lock_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ResourceOwnershipError(f"独占锁内容损坏或不可读：{self.lock_path}") from error
        if (
            not isinstance(metadata, dict)
            or "lock_token" not in metadata
            or "run_id" not in metadata
            or "resource_root" not in metadata
            or "pid" not in metadata
            or metadata["lock_token"] != self.lock_token
            or metadata["run_id"] != self.run_id
            or metadata["resource_root"] != str(self.resource_root)
            or metadata["pid"] != self.pid
        ):
            raise ResourceOwnershipError(f"独占锁归属元数据不匹配，锁已失：{self.lock_path}")

    def release(self) -> None:
        if self._closed:
            return
        fd = self._fd
        self._closed = True
        self._fd = None
        self._identity = None
        if fd is not None:
            os.close(fd)


class _SingleUseRedisConnection(Connection):
    # 即便禁用重试，redis-py 仍可能在 send_packed_command 时重新建连。
    _opened = False

    def _connect(self):
        if self._opened:
            raise ResourceOwnershipError("Redis step=connect code=DISCONNECTED")
        self._opened = True
        return super()._connect()


class ResourceLease:
    """绑定本轮资源清单、实时实例与独占锁的持有凭证，操作前可随时复验。"""

    def __init__(
        self,
        *,
        resources: Mapping[str, Any],
        repo_root: Path,
        mysql_lock: ExclusiveResourceLock | None = None,
        redis_lock: ExclusiveResourceLock | None = None,
        redis_db: int | None = None,
        redis_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.resources = dict(resources)
        self.repo_root = repo_root
        self.mysql_lock = mysql_lock
        self.redis_lock = redis_lock
        self.redis_db = redis_db
        self._redis_factory = Redis if redis_factory is None else redis_factory

    def _assert_redis_lock(self, db: int) -> None:
        if self.redis_lock is None or self.redis_db != db:
            raise ResourceOwnershipError(
                f"当前会话未持有 Redis 逻辑库 {db} 的独占锁（实际持有：{self.redis_db}）"
            )
        self.redis_lock.assert_held()

    @contextmanager
    def _redis_session(self, db: int, *, flush: bool):
        self._assert_redis_lock(db)
        with ExitStack() as cleanup:
            pool = ConnectionPool(
                connection_class=_SingleUseRedisConnection,
                host="127.0.0.1",
                port=self.resources["redis_port"],
                db=db,
                decode_responses=True,
                retry=Retry(NoBackoff(), 0),
            )
            _defer_cleanup(cleanup, "pool_close", pool.close)
            client = _driver_call(
                "connect", self._redis_factory, connection_pool=pool, single_connection_client=True
            )
            _defer_cleanup(cleanup, "close", client.close)
            verify_live_redis(client, self.resources, db=db, repo_root=self.repo_root)
            self.redis_lock.assert_held()
            if flush and _driver_call("flush", client.flushdb) is not True:
                raise ResourceOwnershipError("Redis step=flush code=RESULT_UNKNOWN")
            yield client

    def assert_redis_exclusive(self, db: int) -> None:
        with self._redis_session(db, flush=False):
            pass

    def _clear_redis(self, db: int) -> None:
        with self._redis_session(db, flush=True):
            pass

    async def flush_application_redis(self, client: AsyncRedis) -> bool:
        """从宿主的 default 池独占借一条连接，在原连接上核验并清空 DB 0。"""
        __tracebackhide__ = True
        self._assert_redis_lock(0)
        expected = _expected_redis_directory(self.resources, 0, self.repo_root)
        step = "connect"
        try:
            async with client.client() as session:
                connection = session.connection
                if isinstance(connection.db, bool) or connection.db != 0:
                    raise ResourceOwnershipError("Redis step=verify field=db code=MISMATCH")
                # 零重试仍允许 send_packed_command 在断线后重连。只在独占借用期间禁止它。
                with (
                    patch.object(connection, "retry", AsyncRetry(NoBackoff(), 0)),
                    patch.object(
                        connection,
                        "connect_check_health",
                        side_effect=ResourceOwnershipError("Redis step=connect code=DISCONNECTED"),
                    ),
                ):
                    step = "verify"
                    _verify_redis_directory(
                        await session.config_get("dir"), self.resources, expected
                    )
                    _verify_redis_info(await session.info("server"), self.resources)
                    self._assert_redis_lock(0)
                    step = "flush"
                    if await session.flushdb(asynchronous=True) is not True:
                        raise ResourceOwnershipError("Redis step=flush code=RESULT_UNKNOWN")
                    step = "release"
            return True
        except (RedisError, OSError, ValueError) as error:
            unknown = step == "flush" and not isinstance(error, ResponseError)
            code = "RESULT_UNKNOWN" if unknown else "DRIVER_ERROR"
        raise ResourceOwnershipError(f"Redis step={step} code={code}") from None

    def is_held(self) -> bool:
        try:
            if self.mysql_lock is not None:
                self.mysql_lock.assert_held()
            if self.redis_lock is not None:
                self.redis_lock.assert_held()
        except ResourceOwnershipError:
            return False
        return True


@contextmanager
def bind_application_redis_flush(app, lease: ResourceLease):
    """只绑定当前受管宿主的 default 客户端，保留原 HTTP 和 DAO 调用。"""
    from framework.starter_cache.core.cache_manager import CacheManager

    application = app.state.application_context
    with application.execution():
        client = application.container.get(CacheManager).get_client("default")

    async def flushdb(*, asynchronous: bool) -> bool:
        if asynchronous is not True:
            raise ResourceOwnershipError("Redis step=flush code=ASYNC_REQUIRED")
        return await lease.flush_application_redis(client)

    with patch.object(client, "flushdb", flushdb):
        yield


class OwnedDatabaseHandle(tuple):
    """兼容既有三元组解包 `(resources, name, connection)`，同时携带独占租约 `lease`。"""

    lease: ResourceLease

    def __new__(
        cls,
        resources: dict[str, Any],
        name: str,
        connection: Any,
        *,
        lease: ResourceLease,
    ) -> OwnedDatabaseHandle:
        instance = super().__new__(cls, (resources, name, connection))
        instance.lease = lease
        return instance


@contextmanager
def owned_mysql_database(
    *,
    resource_value: str,
    default_prefix: str,
    purpose: str,
    repo_root: Path | None = None,
    prefix_env: str | None = "DUSHAN_TEST_DATABASE_PREFIX",
    sql_files: Iterable[Path] = (),
    include_redis_db: int | None = None,
    open_work_connection: bool = True,
    connect_fn: Callable[..., Any] | None = None,
    redis_factory: Callable[..., Any] | None = None,
):
    """先验库名、任务根、清单、独占锁与实时实例，再建库、可选清 Redis，退出仅回收已创建库。"""
    resolved_repo = REPO_ROOT if repo_root is None else Path(os.path.realpath(repo_root))
    name = build_isolated_database_name(default_prefix, env_var=prefix_env, dialect="mysql")
    quoted_name = quote_database_identifier(name, dialect="mysql")
    resources = load_system_resources(resource_value, repo_root=resolved_repo)
    if include_redis_db is not None:
        if isinstance(include_redis_db, bool) or not isinstance(include_redis_db, int):
            raise ResourceOwnershipError(f"Redis 逻辑库号非法：{include_redis_db!r}")
        if include_redis_db not in resources["allowed_redis_dbs"]:
            raise ResourceOwnershipError(
                f"Redis 逻辑库 {include_redis_db} 不在许可列表 {resources['allowed_redis_dbs']} 中"
            )

    resource_root = Path(resources["resource_root"])
    lock_dir = Path(resources["lock_dir"])
    mysql_lock = ExclusiveResourceLock(
        lock_dir / "mysql-instance.lock",
        resource_root=resource_root,
        run_id=resources["run_id"],
        purpose=f"{purpose}:mysql",
    )
    redis_lock = (
        ExclusiveResourceLock(
            lock_dir / f"redis-db-{include_redis_db}.lock",
            resource_root=resource_root,
            run_id=resources["run_id"],
            purpose=f"{purpose}:redis-db-{include_redis_db}",
        )
        if include_redis_db is not None
        else None
    )

    connector = pymysql.connect if connect_fn is None else connect_fn
    work_connection = None

    with ExitStack() as lifetime, ExitStack() as mysql:
        mysql_lock.acquire()
        lifetime.callback(mysql_lock.release)
        if redis_lock is not None:
            redis_lock.acquire()
            lifetime.callback(redis_lock.release)
        lease = ResourceLease(
            resources=resources,
            repo_root=resolved_repo,
            mysql_lock=mysql_lock,
            redis_lock=redis_lock,
            redis_db=include_redis_db,
            redis_factory=redis_factory,
        )

        # 管理连接禁用 MULTI_STATEMENTS，仅用于身份核验与受控单语句建删库。
        admin_connection = _driver_call(
            "admin_connect",
            connector,
            host="127.0.0.1",
            port=resources["mysql_port"],
            user="root",
            password="",
            autocommit=True,
            charset="utf8mb4",
            client_flag=0,
        )
        _defer_cleanup(mysql, "admin_close", admin_connection.close)
        verify_live_mysql(admin_connection, resources, repo_root=resolved_repo)
        mysql_lock.assert_held()

        def create_database():
            with admin_connection.cursor() as cursor:
                cursor.execute(
                    f"CREATE DATABASE {quoted_name} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
                cursor.execute(database_marker_sql(name, "mysql", resources["run_id"]))

        def drop_database():
            mysql_lock.assert_held()
            verify_live_mysql(admin_connection, resources, repo_root=resolved_repo, owned_name=name)
            with admin_connection.cursor() as cursor:
                cursor.execute(f"DROP DATABASE {quoted_name}")

        _driver_call("create", create_database)
        _defer_cleanup(mysql, "drop", drop_database)
        sql_file_list = list(sql_files)
        if open_work_connection or sql_file_list:
            work_connection = _driver_call(
                "work_connect",
                connector,
                host="127.0.0.1",
                port=resources["mysql_port"],
                user="root",
                password="",
                database=name,
                autocommit=True,
                charset="utf8mb4",
                client_flag=CLIENT.MULTI_STATEMENTS if sql_file_list else 0,
            )
            _defer_cleanup(mysql, "work_close", work_connection.close)
            mysql_lock.assert_held()
            verify_live_mysql(
                work_connection,
                resources,
                repo_root=resolved_repo,
                owned_name=name,
                work_connection=True,
            )
            if sql_file_list:

                def import_sql():
                    with work_connection.cursor() as cursor:
                        for sql_file in sql_file_list:
                            cursor.execute(sql_file.read_text(encoding="utf-8"))
                            while cursor.nextset():
                                pass

                _driver_call("import", import_sql)

        if include_redis_db is not None:
            lease._clear_redis(include_redis_db)
            _defer_cleanup(lifetime, "Redis_exit", lease._clear_redis, include_redis_db)

        yield OwnedDatabaseHandle(
            resources,
            name,
            work_connection if work_connection is not None else admin_connection,
            lease=lease,
        )


@contextmanager
def owned_redis_database(
    *,
    resource_value: str,
    db: int,
    purpose: str,
    repo_root: Path | None = None,
    redis_factory: Callable[..., Any] | None = None,
):
    """验证任务根、清单、许可库号、实时 Redis 实例与独占锁后，进入/退出前各复验再清理。"""
    resolved_repo = REPO_ROOT if repo_root is None else Path(os.path.realpath(repo_root))
    resources = load_system_resources(resource_value, repo_root=resolved_repo)
    if isinstance(db, bool) or not isinstance(db, int):
        raise ResourceOwnershipError(f"Redis 逻辑库号必须为整数：{db!r}")
    if db not in resources["allowed_redis_dbs"]:
        raise ResourceOwnershipError(
            f"Redis 逻辑库 {db} 不在许可列表 {resources['allowed_redis_dbs']} 中"
        )
    resource_root = Path(resources["resource_root"])
    lock = ExclusiveResourceLock(
        Path(resources["lock_dir"]) / f"redis-db-{db}.lock",
        resource_root=resource_root,
        run_id=resources["run_id"],
        purpose=purpose,
    )
    lease = ResourceLease(
        resources=resources,
        repo_root=resolved_repo,
        redis_lock=lock,
        redis_db=db,
        redis_factory=redis_factory,
    )
    with ExitStack() as lifetime:
        lock.acquire()
        lifetime.callback(lock.release)
        client = lifetime.enter_context(lease._redis_session(db, flush=True))
        _defer_cleanup(lifetime, "Redis_exit", lease._clear_redis, db)
        yield resources, client, lock


class _TestBindingMiddleware:
    """仅供隔离测试宿主使用的只读绑定探针，供浏览器脚本核对站点与后端实连归属。"""

    def __init__(self, app: Any, *, binding_provider: Callable[[], dict[str, Any]]) -> None:
        self.app = app
        self.binding_provider = binding_provider

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] == "GET"
            and scope["path"] == TEST_BINDING_PATH
        ):
            payload = self.binding_provider()
            status = 200 if payload["lockHeld"] else 409
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": status,
                    "headers": [
                        (b"content-type", b"application/json; charset=utf-8"),
                        (b"cache-control", b"no-store"),
                        (b"content-length", str(len(body)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body, "more_body": False})
            return
        await self.app(scope, receive, send)


def install_test_binding_middleware(
    app: Any, *, binding_provider: Callable[[], dict[str, Any]]
) -> None:
    app.add_middleware(_TestBindingMiddleware, binding_provider=binding_provider)

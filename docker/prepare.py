import argparse
import asyncio
import base64
import ipaddress
import json
import os
import re
import secrets
import shutil
import sqlite3
import stat
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import parse_qsl, urlsplit

import bcrypt
import yaml

_MISSING = object()


class _CanonicalOrigin(NamedTuple):
    origin: str
    is_https: bool


class BootstrapOutcome(StrEnum):
    NOT_EXECUTED = "not_executed"
    ROLLED_BACK = "rolled_back"
    NOT_COMMITTED = "not_committed"
    COMMITTED = "committed"
    UNKNOWN = "unknown"


class BootstrapErrorCode(StrEnum):
    COMMITTED = "BOOTSTRAP_COMMITTED"
    INVALID_DB_URL = "BOOTSTRAP_INVALID_DB_URL"
    INVALID_CREDENTIALS = "BOOTSTRAP_INVALID_CREDENTIALS"
    CONNECTION_FAILED = "BOOTSTRAP_CONNECTION_FAILED"
    TX_MODE_UNKNOWN = "BOOTSTRAP_TX_MODE_UNKNOWN"
    TX_MODE_UNSUPPORTED = "BOOTSTRAP_TX_MODE_UNSUPPORTED"
    TX_NESTED = "BOOTSTRAP_TX_NESTED"
    STATE_CONFLICT = "BOOTSTRAP_STATE_CONFLICT"
    ROWCOUNT_MISMATCH = "BOOTSTRAP_ROWCOUNT_MISMATCH"
    FINAL_STATE_MISMATCH = "BOOTSTRAP_FINAL_STATE_MISMATCH"
    PRE_COMMIT_FAILED = "BOOTSTRAP_PRE_COMMIT_FAILED"
    ROLLBACK_FAILED = "BOOTSTRAP_ROLLBACK_FAILED"
    COMMIT_CONFIRMED_AFTER_ERROR = "BOOTSTRAP_COMMIT_CONFIRMED_AFTER_ERROR"
    COMMIT_NOT_APPLIED = "BOOTSTRAP_COMMIT_NOT_APPLIED"
    COMMIT_STATE_MISMATCH = "BOOTSTRAP_COMMIT_STATE_MISMATCH"
    COMMIT_OUTCOME_UNKNOWN = "BOOTSTRAP_COMMIT_OUTCOME_UNKNOWN"
    POST_COMMIT_CLEANUP_FAILED = "BOOTSTRAP_POST_COMMIT_CLEANUP_FAILED"


@dataclass(frozen=True, slots=True)
class BootstrapResult:
    outcome: BootstrapOutcome
    code: BootstrapErrorCode
    dialect: str
    origin: str
    retryable: bool


@dataclass(frozen=True, slots=True)
class _BootstrapSnapshot:
    file_rows: tuple[tuple[Any, ...], ...]
    client_rows: tuple[tuple[Any, ...], ...]
    user_rows: tuple[tuple[Any, ...], ...]


class BootstrapError(RuntimeError):
    """首次初始化受控异常基类，携带明确主结果、错误码与重试判定。"""

    def __init__(
        self,
        message: str,
        *,
        code: BootstrapErrorCode,
        outcome: BootstrapOutcome,
        retryable: bool,
    ) -> None:
        super().__init__(f"[{code.value}] {message}")
        self.code = code
        self.outcome = outcome
        self.retryable = retryable
        self.rollback_error: BaseException | None = None
        self.cleanup_error: BaseException | None = None


class BootstrapPreCommitError(BootstrapError):
    """提交前失败（事务模式无效、状态冲突、影响行数/终态不符或提交前执行/回滚失败）。"""


class BootstrapCommitOutcomeError(BootstrapError):
    """提交阶段报错后的回读裁决异常（区分已提交、未提交、状态冲突与仍未知）。"""


class BootstrapPostCommitCleanupError(BootstrapError):
    """确认提交成功后的资源释放异常，保留已提交主结果与受控错误码。"""

    def __init__(
        self,
        message: str,
        *,
        code: BootstrapErrorCode,
        primary_result: BootstrapResult,
        cleanup_error: BaseException,
    ) -> None:
        super().__init__(
            message,
            code=code,
            outcome=primary_result.outcome,
            retryable=False,
        )
        self.primary_result = primary_result
        self.cleanup_error = cleanup_error


class _PrepareArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse 的原始错误包含未识别的参数和值。
        self.print_usage(sys.stderr)
        self.exit(2, "BOOTSTRAP_INVALID_ARGUMENTS\n")


class _AsyncBootstrapConnectionBridge:
    """将 SQLAlchemy AsyncConnection 桥接为非自动提交 DB-API 连接，供 CLI 统一走 apply_bootstrap。"""

    def __init__(self, async_conn: Any, loop: asyncio.AbstractEventLoop) -> None:
        self._conn = async_conn
        self._loop = loop

    def begin(self, dialect: str) -> bool:
        """在事件循环中核实驱动模式并开启事务，返回实际的自动提交标志。"""

        async def _begin() -> bool:
            raw = await self._conn.get_raw_connection()
            mode = Prepare._connection_autocommit(raw.dbapi_connection, dialect)
            if mode:
                raise BootstrapPreCommitError(
                    "首次激活连接不能使用驱动自动提交模式",
                    code=BootstrapErrorCode.TX_MODE_UNSUPPORTED,
                    outcome=BootstrapOutcome.NOT_EXECUTED,
                    retryable=False,
                )
            await self._conn.begin()
            if dialect in Prepare._MYSQL_FAMILY_DIALECTS:
                # MySQL 协议的握手标志不能证明服务端会话已关闭自动提交。
                result = await self._conn.exec_driver_sql(
                    "SELECT @@autocommit", execution_options={"no_parameters": True}
                )
                server_mode = result.scalar_one()
                if type(server_mode) is not int or server_mode != 0:
                    raise BootstrapPreCommitError(
                        "无法确认服务端会话已关闭自动提交",
                        code=BootstrapErrorCode.TX_MODE_UNKNOWN,
                        outcome=BootstrapOutcome.NOT_EXECUTED,
                        retryable=False,
                    )
            return mode

        try:
            return asyncio.run_coroutine_threadsafe(_begin(), self._loop).result()
        except BootstrapPreCommitError:
            raise
        except Exception:
            raise BootstrapPreCommitError(
                "无法确认驱动事务模式或开启事务",
                code=BootstrapErrorCode.TX_MODE_UNKNOWN,
                outcome=BootstrapOutcome.NOT_EXECUTED,
                retryable=False,
            ) from None

    def cursor(self) -> "_AsyncBootstrapCursorBridge":
        return _AsyncBootstrapCursorBridge(self._conn, self._loop)

    def commit(self) -> None:
        asyncio.run_coroutine_threadsafe(self._conn.commit(), self._loop).result()

    def rollback(self) -> None:
        async def _rollback() -> None:
            # SQLAlchemy 会跳过已失效连接或已结束事务的底层回滚。
            if self._conn.invalidated or not self._conn.in_transaction():
                raise RuntimeError("原连接或事务已失效，无法确认回滚")
            await self._conn.rollback()

        asyncio.run_coroutine_threadsafe(_rollback(), self._loop).result()

    def close(self) -> None:
        asyncio.run_coroutine_threadsafe(self._conn.close(), self._loop).result()


class _AsyncBootstrapCursorBridge:
    def __init__(self, async_conn: Any, loop: asyncio.AbstractEventLoop) -> None:
        self._conn = async_conn
        self._loop = loop
        self._rows: list[tuple[Any, ...]] = []
        self._index = 0
        self.rowcount = -1

    def execute(self, statement: str) -> None:
        async def _run() -> tuple[int, list[tuple[Any, ...]]]:
            # MySQL 系的字面量已校验，传空元组会让 aiomysql 再次格式化其中的百分号。
            if self._conn.dialect.name in Prepare._MYSQL_FAMILY_DIALECTS:
                result = await self._conn.exec_driver_sql(
                    statement, execution_options={"no_parameters": True}
                )
            else:
                result = await self._conn.exec_driver_sql(statement)
            rows = [tuple(row) for row in result.fetchall()] if result.returns_rows else []
            return result.rowcount, rows

        self.rowcount, self._rows = asyncio.run_coroutine_threadsafe(_run(), self._loop).result()
        self._index = 0

    def fetchone(self) -> tuple[Any, ...] | None:
        if self._index >= len(self._rows):
            return None
        row = self._rows[self._index]
        self._index += 1
        return row

    def fetchall(self) -> list[tuple[Any, ...]]:
        rest = self._rows[self._index :]
        self._index = len(self._rows)
        return rest

    def close(self) -> None:
        self._rows = []


class Prepare:
    """生成独立部署的凭据、application 配置，并提供七方言统一的首次激活执行器。"""

    DESKBASE_ORIGINS = ("http://tauri.localhost", "tauri://localhost")
    SUPPORTED_DIALECTS: tuple[str, ...] = (
        "mysql",
        "tidb",
        "oceanbase",
        "postgresql",
        "opengauss",
        "kingbase",
        "dm",
    )
    DIALECT_DRIVER_NAMES: Mapping[str, str] = {
        "mysql": "mysql+aiomysql",
        "tidb": "mysql+aiomysql",
        "oceanbase": "oceanbase+aiomysql",
        "postgresql": "postgresql+asyncpg",
        "opengauss": "opengauss+asyncpg",
        "kingbase": "kingbase+asyncpg",
        "dm": "dm+dushan_async",
    }
    DOCKER_SECRET_FILES: tuple[str, ...] = (
        "mysql-password",
        "mysql-root-password",
        "redis-password",
        "postgres-password",
        "grafana-password",
    )
    REQUIRED_SQL_FILES: tuple[str, ...] = (
        "system/00_module_system.sql",
        "system/01_system_data.sql",
        "system/02_system_dict_data.sql",
        "system/03_system_menu_data_system.sql",
        "infra/00_module_infra.sql",
        "infra/01_infra_data.sql",
        "infra/02_system_menu_data_infra.sql",
        "infra/03_infra_mq_data.sql",
        "member/00_module_member.sql",
        "member/01_member_data.sql",
        "member/02_system_dict_data_member.sql",
        "member/03_system_menu_data_member.sql",
        "crm/00_module_crm.sql",
        "crm/01_bpm_data.sql",
        "crm/02_system_dict_data_bpm.sql",
        "crm/03_system_menu_data_crm.sql",
        # IM 八表先建，配置及客服调度任务依赖已导入的 infra_job。
        "im/00_module_im.sql",
        "im/01_im_data.sql",
        "im/03_system_menu_data_im.sql",
        "pay/00_module_pay.sql",
        "pay/01_pay_data.sql",
        "pay/03_system_menu_data_pay.sql",
        "product/00_module_product.sql",
        "product/03_system_menu_data_product.sql",
        "trade/00_module_trade.sql",
        "trade/01_trade_data.sql",
        "ai/00_module_ai.sql",
        "ai/01_ai_data.sql",
        "ai/02_system_dict_data_ai.sql",
        "ai/03_system_menu_data_ai.sql",
    )
    _BOOLEAN_KEYWORD_DIALECTS: frozenset[str] = frozenset({"postgresql", "opengauss", "kingbase"})
    _MYSQL_FAMILY_DIALECTS: frozenset[str] = frozenset({"mysql", "tidb", "oceanbase"})
    UNINITIALIZED_SENTINEL: str = "!UNINITIALIZED!"
    DEFAULT_FILE_CONFIG_SEED_DOMAIN: str = "http://localhost:48080"
    ADMIN_USER_ID: int = 10100000010001
    EXAMPLE_USER_IDS: tuple[int, ...] = (10100000010002, 10100000010003, 10100000010004)
    DEFAULT_FILE_CONFIG_ID: int = 10300000040001
    _FORBIDDEN_CLIENT_SECRETS: frozenset[str] = frozenset(
        {"dushan-default-secret", "dushan-member-secret", UNINITIALIZED_SENTINEL}
    )
    _BCRYPT_HASH_PATTERN = re.compile(
        r"^\$2b\$(?:1[2-6])\$[./A-Za-z0-9]{21}[.Oeu][./A-Za-z0-9]{31}$"
    )
    _CLIENT_SECRET_PATTERN = re.compile(r"^[A-Za-z0-9!@#$%^&*._-]{32,128}$")
    _CLIENT_SECRET_CLASS_PATTERNS = (
        re.compile(r"[a-z]"),
        re.compile(r"[A-Z]"),
        re.compile(r"\d"),
        re.compile(r"[^A-Za-z0-9]"),
    )
    _HOSTNAME_PATTERN = re.compile(
        r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$"
    )
    _IPV4_CANDIDATE_PATTERN = re.compile(r"^[0-9.]+$")
    _HEX_LABEL_PATTERN = re.compile(r"^0x[0-9a-f]*$")

    @staticmethod
    def _repo_root() -> Path:
        return Path(__file__).resolve().parents[1]

    @staticmethod
    def _parse_origin(origin: str) -> _CanonicalOrigin:
        if not isinstance(origin, str) or not origin:
            raise ValueError("origin 必须是非空字符串")
        if any(
            character.isspace()
            or ord(character) < 32
            or 0x7F <= ord(character) <= 0x9F
            or character in {"'", '"', "\\", "?", "#"}
            for character in origin
        ):
            raise ValueError("origin 不得包含空白、控制字符、引号、反斜杠、查询串或片段")
        parsed = urlsplit(origin)
        if parsed.netloc.endswith(":"):
            raise ValueError("origin 端口不能为空")
        try:
            port = parsed.port
        except ValueError as error:
            raise ValueError("origin 端口必须在 1～65535 之间") from error
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("origin 必须是浏览器可访问的 HTTP(S) 站点源，不带路径或凭据")
        if port is not None and not 1 <= port <= 65535:
            raise ValueError("origin 端口必须在 1～65535 之间")

        raw_host = parsed.hostname
        if parsed.netloc.startswith("["):
            if "%" in raw_host:
                raise ValueError("origin IPv6 主机不得包含区域标识")
            try:
                canonical_host = str(ipaddress.IPv6Address(raw_host))
            except ValueError as error:
                raise ValueError("origin IPv6 主机地址非法") from error
            host_part = f"[{canonical_host}]"
            is_loopback = canonical_host == "::1"
        else:
            if any(ch in raw_host for ch in (":", "[", "]", "%")):
                raise ValueError("origin 主机名包含非法字符")
            try:
                ascii_host = raw_host.encode("idna").decode("ascii").lower()
                roundtrip_host = (
                    ascii_host.encode("ascii").decode("idna").encode("idna").decode("ascii").lower()
                )
            except UnicodeError as error:
                raise ValueError("origin 主机名 IDNA 编码非法") from error
            if roundtrip_host != ascii_host:
                raise ValueError("origin 主机名 IDNA 编码非法")
            if (
                not 1 <= len(ascii_host) <= 253
                or Prepare._HOSTNAME_PATTERN.fullmatch(ascii_host) is None
            ):
                raise ValueError("origin 主机名格式非法")
            if Prepare._IPV4_CANDIDATE_PATTERN.fullmatch(ascii_host):
                try:
                    ascii_host = str(ipaddress.IPv4Address(ascii_host))
                except ValueError as error:
                    raise ValueError("origin IPv4 主机地址非法") from error
            else:
                last_label = ascii_host.rsplit(".", 1)[-1]
                if last_label.isdigit():
                    raise ValueError("origin 主机名末级标签不得为纯数字")
                if Prepare._HEX_LABEL_PATTERN.fullmatch(last_label) is not None:
                    raise ValueError("origin 主机名末级标签不得为十六进制数字格式")
            host_part = ascii_host
            is_loopback = ascii_host in {"localhost", "127.0.0.1"}

        if parsed.scheme == "http" and not is_loopback:
            raise ValueError("非回环部署必须配置可信 HTTPS")
        default_port = 443 if parsed.scheme == "https" else 80
        effective_port = None if port == default_port else port
        normalized = f"{parsed.scheme}://{host_part}" + (
            f":{effective_port}" if effective_port is not None else ""
        )
        if len(f"{normalized}/favicon.ico") > 255:
            raise ValueError("origin 过长，拼接默认图标路径后超过 255 字符上限")
        return _CanonicalOrigin(origin=normalized, is_https=parsed.scheme == "https")

    @staticmethod
    def _validate_origin(origin: str) -> str:
        return Prepare._parse_origin(origin).origin

    @staticmethod
    def _resolve_mysql_sql_files(root: Path) -> list[Path]:
        """按安装清单校验 MySQL 发布 SQL，拒绝缺件、空文件或未登记文件。"""
        source = root / "dushan-backend" / "sql" / "mysql"
        if not source.is_dir():
            raise FileNotFoundError(f"缺少 MySQL 初始化 SQL 目录：{source}")
        expected = list(Prepare.REQUIRED_SQL_FILES)
        expected_set = set(expected)
        missing = [relative for relative in expected if not (source / relative).is_file()]
        if missing:
            raise FileNotFoundError(f"缺少必需的发布 SQL 文件：{missing}")
        empty = [relative for relative in expected if (source / relative).stat().st_size == 0]
        if empty:
            raise ValueError(f"发布 SQL 文件为空：{empty}")
        actual_set = {
            path.relative_to(source).as_posix() for path in source.rglob("*.sql") if path.is_file()
        }
        extra = sorted(actual_set - expected_set)
        if extra:
            raise ValueError(f"发现未登记的发布 SQL 文件：{extra}")
        crm_schema = (source / "crm/00_module_crm.sql").read_text(encoding="utf-8")
        for table in ("rule", "instance", "task", "cc"):
            if f"CREATE TABLE crm_bpm_{table} (" not in crm_schema:
                raise ValueError(f"审批初始化 SQL 缺少表：crm_bpm_{table}")
        seed = (source / "crm/01_bpm_data.sql").read_text(encoding="utf-8")
        # 通知编码在表上没有唯一约束，核对所有模块的初装数据，避免同码投往错误账号域。
        seeds = "\n".join(
            (source / relative).read_text(encoding="utf-8")
            for relative in expected
            if not Path(relative).name.startswith("00_")
        ).casefold()
        if (
            seeds.count("'crm_receivable_settle'") != 1
            or (
                "(10300000070001, 'CRM_RECEIVABLE_SETTLE', 1, 0, '[]', NULL, '[]', '[]', "
                "'system', NOW(), 'system', NOW(), 0);"
            )
            not in seed
        ):
            raise ValueError("审批初始规则无效")
        for index, code in enumerate(("bpm_task_pending", "bpm_result_cc", "bpm_instance_result")):
            # 只接受发布清单约定的员工域、站内信、启用的内置模板。
            prefix = f"({10100000100701 + index}, '{code}', "
            suffix = (
                """, 3, 2, '["INTERNAL"]', NULL, NULL, '系统', 1, 1, """
                "'system', NOW(), 'system', NOW(), 0)"
            )
            if seeds.count(f"'{code}'") != 1 or not any(
                line.startswith(prefix) and line.endswith(suffix + end)
                for line in seed.splitlines()
                for end in (",", ";")
            ):
                raise ValueError(f"审批通知模板无效：{code}")
        im_schema = (source / "im/00_module_im.sql").read_text(encoding="utf-8")
        for table in ("im_service_session", "im_reception", "im_service_event", "im_agent_state"):
            if f"CREATE TABLE {table} (" not in im_schema:
                raise ValueError(f"IM 初始化 SQL 缺少客服表：{table}")
        pay_schema = (source / "pay/00_module_pay.sql").read_text(encoding="utf-8")
        for table in (
            "app",
            "channel",
            "order",
            "attempt",
            "receipt",
            "refund",
            "notice",
            "notice_log",
            "demo_order",
        ):
            if f"CREATE TABLE pay_{table} (" not in pay_schema:
                raise ValueError(f"支付初始化 SQL 缺少表：pay_{table}")
        trade_schema = (source / "trade/00_module_trade.sql").read_text(encoding="utf-8")
        for table in ("trade_order", "trade_order_log", "trade_refund"):
            if f"CREATE TABLE {table} (" not in trade_schema:
                raise ValueError(f"商城交易初始化 SQL 缺少表：{table}")
        ai_schema = (source / "ai/00_module_ai.sql").read_text(encoding="utf-8")
        for table in (
            "provider",
            "tool_policy",
            "model",
            "conversation",
            "message",
            "usage",
            "action",
        ):
            if f"CREATE TABLE ai_{table} (" not in ai_schema:
                raise ValueError(f"AI 初始化 SQL 缺少表：ai_{table}")
        return [source / relative for relative in expected]

    @staticmethod
    def _validate_dialect(dialect: str) -> str:
        if dialect not in Prepare.SUPPORTED_DIALECTS:
            raise ValueError(f"不支持的数据库方言：{dialect!r}")
        return dialect

    @staticmethod
    def generate_client_secret() -> str:
        """生成满足 OAuth2 客户端强密钥策略的唯一随机密钥。"""
        return "Aa9!" + secrets.token_hex(30)

    @staticmethod
    def _validate_client_secret(secret: str, label: str) -> None:
        if (
            not isinstance(secret, str)
            or secret in Prepare._FORBIDDEN_CLIENT_SECRETS
            or Prepare._CLIENT_SECRET_PATTERN.fullmatch(secret) is None
            or sum(
                bool(pattern.search(secret)) for pattern in Prepare._CLIENT_SECRET_CLASS_PATTERNS
            )
            < 3
        ):
            raise ValueError(
                f"{label} 必须为 32～128 位独立随机密钥，且至少包含大小写字母、数字、符号中的三类"
            )

    @staticmethod
    def _validate_client_secrets(default: str, member: str) -> tuple[str, str]:
        Prepare._validate_client_secret(default, "default 客户端密钥")
        Prepare._validate_client_secret(member, "member 客户端密钥")
        if default == member:
            raise ValueError("default 与 member 客户端不得复用同一密钥")
        return default, member

    @staticmethod
    def _validate_password_hash(password_hash: str) -> str:
        if (
            not isinstance(password_hash, str)
            or Prepare._BCRYPT_HASH_PATTERN.fullmatch(password_hash) is None
        ):
            raise ValueError("管理员密码必须为合法的 bcrypt ($2b$12..16) 哈希")
        return password_hash

    @staticmethod
    def _bool_literals(dialect: str) -> tuple[str, str]:
        if dialect in Prepare._BOOLEAN_KEYWORD_DIALECTS:
            return "FALSE", "TRUE"
        return "0", "1"

    @staticmethod
    def _connection_autocommit(connection: Any, dialect: str) -> bool:
        """在获取游标前核实事务模式，达梦驱动的 autocommit 属性用整数 0 和 1 表示。"""
        if isinstance(connection, sqlite3.Connection):
            if connection.autocommit is False:
                return False
            if connection.in_transaction:
                raise BootstrapPreCommitError(
                    "连接已处于未结束事务中，拒绝嵌套执行首次初始化",
                    code=BootstrapErrorCode.TX_NESTED,
                    outcome=BootstrapOutcome.NOT_EXECUTED,
                    retryable=False,
                )
            if connection.autocommit is True:
                return True
            if connection.autocommit == sqlite3.LEGACY_TRANSACTION_CONTROL:
                if connection.isolation_level is None:
                    return True
                if isinstance(connection.isolation_level, str):
                    return False
            raise BootstrapPreCommitError(
                "SQLite 连接事务模式无法识别，拒绝执行首次初始化",
                code=BootstrapErrorCode.TX_MODE_UNKNOWN,
                outcome=BootstrapOutcome.NOT_EXECUTED,
                retryable=False,
            )

        get_autocommit = getattr(connection, "get_autocommit", _MISSING)
        if get_autocommit is not _MISSING:
            if not callable(get_autocommit):
                raise BootstrapPreCommitError(
                    "连接 get_autocommit 属性不可调用，无法确认事务模式",
                    code=BootstrapErrorCode.TX_MODE_UNKNOWN,
                    outcome=BootstrapOutcome.NOT_EXECUTED,
                    retryable=False,
                )
            mode = get_autocommit()
            if type(mode) is not bool:
                raise BootstrapPreCommitError(
                    "连接 get_autocommit() 未返回明确布尔事务模式，拒绝执行首次初始化",
                    code=BootstrapErrorCode.TX_MODE_UNKNOWN,
                    outcome=BootstrapOutcome.NOT_EXECUTED,
                    retryable=False,
                )
            return mode

        autocommit_attr = getattr(connection, "autocommit", _MISSING)
        if type(autocommit_attr) is bool:
            return autocommit_attr
        if dialect == "dm" and type(autocommit_attr) is int and autocommit_attr in (0, 1):
            return autocommit_attr == 1

        raise BootstrapPreCommitError(
            "连接未声明明确的布尔 autocommit 事务模式，拒绝执行首次初始化",
            code=BootstrapErrorCode.TX_MODE_UNKNOWN,
            outcome=BootstrapOutcome.NOT_EXECUTED,
            retryable=False,
        )

    @staticmethod
    def _parse_bool_flag(value: Any) -> bool | None:
        if type(value) is bool:
            return value
        if type(value) is int and value in (0, 1):
            return value == 1
        if isinstance(value, (bytes, bytearray)) and value in (b"\x00", b"\x01"):
            return value == b"\x01"
        return None

    @staticmethod
    def _parse_json_object(raw_value: Any) -> dict[str, Any] | None:
        if isinstance(raw_value, dict):
            return raw_value
        if isinstance(raw_value, (bytes, bytearray)):
            try:
                decoded = json.loads(raw_value.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None
            return decoded if isinstance(decoded, dict) else None
        if isinstance(raw_value, str):
            try:
                decoded = json.loads(raw_value)
            except json.JSONDecodeError:
                return None
            return decoded if isinstance(decoded, dict) else None
        return None

    @staticmethod
    def _read_bootstrap_snapshot(cursor: Any, *, lock_rows: bool) -> _BootstrapSnapshot:
        """按固定表序读取（并在支持方言下加行级 FOR UPDATE 锁）全部首次初始化目标记录。"""
        lock_clause = " FOR UPDATE" if lock_rows else ""
        all_user_ids = ", ".join(
            str(uid) for uid in (Prepare.ADMIN_USER_ID, *Prepare.EXAMPLE_USER_IDS)
        )
        cursor.execute(
            f"SELECT id, storage, config, deleted FROM infra_file_config "
            f"WHERE id={Prepare.DEFAULT_FILE_CONFIG_ID}{lock_clause}"
        )
        file_rows = tuple(tuple(row) for row in cursor.fetchall())

        cursor.execute(
            "SELECT client_id, secret, logo, status, deleted FROM system_oauth2_client "
            f"WHERE client_id IN ('default', 'member') ORDER BY id{lock_clause}"
        )
        client_rows = tuple(tuple(row) for row in cursor.fetchall())

        cursor.execute(
            "SELECT id, password, status, must_change_password, deleted FROM system_users "
            f"WHERE id IN ({all_user_ids}) ORDER BY id{lock_clause}"
        )
        user_rows = tuple(tuple(row) for row in cursor.fetchall())
        return _BootstrapSnapshot(
            file_rows=file_rows,
            client_rows=client_rows,
            user_rows=user_rows,
        )

    @staticmethod
    def _matches_initial_sentinel(snapshot: _BootstrapSnapshot) -> bool:
        if len(snapshot.file_rows) != 1:
            return False
        file_id, storage, raw_config, file_deleted = snapshot.file_rows[0]
        if (
            file_id != Prepare.DEFAULT_FILE_CONFIG_ID
            or storage != 1
            or Prepare._parse_bool_flag(file_deleted) is not False
            or Prepare._parse_json_object(raw_config)
            != {"domain": Prepare.DEFAULT_FILE_CONFIG_SEED_DOMAIN}
        ):
            return False

        if len(snapshot.client_rows) != 2:
            return False
        clients_by_id = {row[0]: row[1:] for row in snapshot.client_rows}
        if set(clients_by_id) != {"default", "member"}:
            return False
        for client_id in ("default", "member"):
            secret, _logo, status, deleted = clients_by_id[client_id]
            if (
                secret != Prepare.UNINITIALIZED_SENTINEL
                or status != 0
                or Prepare._parse_bool_flag(deleted) is not False
            ):
                return False

        expected_user_ids = {Prepare.ADMIN_USER_ID, *Prepare.EXAMPLE_USER_IDS}
        if len(snapshot.user_rows) != len(expected_user_ids):
            return False
        users_by_id = {row[0]: row[1:] for row in snapshot.user_rows}
        if set(users_by_id) != expected_user_ids:
            return False
        for uid in expected_user_ids:
            password, status, _must_change, deleted = users_by_id[uid]
            if (
                password != Prepare.UNINITIALIZED_SENTINEL
                or status != 0
                or Prepare._parse_bool_flag(deleted) is not False
            ):
                return False
        return True

    @staticmethod
    def _matches_expected_final(
        snapshot: _BootstrapSnapshot,
        *,
        admin_password_hash: str,
        default_client_secret: str,
        member_client_secret: str,
        origin: str,
    ) -> bool:
        if len(snapshot.file_rows) != 1:
            return False
        file_id, storage, raw_config, file_deleted = snapshot.file_rows[0]
        if (
            file_id != Prepare.DEFAULT_FILE_CONFIG_ID
            or storage != 1
            or Prepare._parse_bool_flag(file_deleted) is not False
            or Prepare._parse_json_object(raw_config) != {"domain": origin}
        ):
            return False

        if len(snapshot.client_rows) != 2:
            return False
        clients_by_id = {row[0]: row[1:] for row in snapshot.client_rows}
        if set(clients_by_id) != {"default", "member"}:
            return False
        expected_logo = f"{origin}/favicon.ico"
        for client_id, expected_secret in (
            ("default", default_client_secret),
            ("member", member_client_secret),
        ):
            secret, logo, status, deleted = clients_by_id[client_id]
            if (
                secret != expected_secret
                or logo != expected_logo
                or status != 1
                or Prepare._parse_bool_flag(deleted) is not False
            ):
                return False

        expected_user_ids = {Prepare.ADMIN_USER_ID, *Prepare.EXAMPLE_USER_IDS}
        if len(snapshot.user_rows) != len(expected_user_ids):
            return False
        users_by_id = {row[0]: row[1:] for row in snapshot.user_rows}
        if set(users_by_id) != expected_user_ids:
            return False
        admin_password, admin_status, admin_must_change, admin_deleted = users_by_id[
            Prepare.ADMIN_USER_ID
        ]
        if (
            admin_password != admin_password_hash
            or admin_status != 1
            or Prepare._parse_bool_flag(admin_must_change) is not True
            or Prepare._parse_bool_flag(admin_deleted) is not False
        ):
            return False
        for uid in Prepare.EXAMPLE_USER_IDS:
            password, status, _must_change, deleted = users_by_id[uid]
            if (
                password != Prepare.UNINITIALIZED_SENTINEL
                or status != 0
                or Prepare._parse_bool_flag(deleted) is not False
            ):
                return False
        return True

    @staticmethod
    def _readback_after_commit_error(
        *,
        connection: Any,
        is_sqlite: bool,
        admin_password_hash: str,
        default_client_secret: str,
        member_client_secret: str,
        origin: str,
        readback_connection_factory: Callable[[], Any] | None,
    ) -> tuple[BootstrapOutcome, BootstrapErrorCode, str, BaseException | None]:
        """提交阶段异常后不盲目回滚或重做，先按已提交视图回读再报告已提交/未提交/仍未知。"""
        readback_conn: Any = None
        owns_readback_conn = False
        readback_cleanup_error: BaseException | None = None
        if readback_connection_factory is not None:
            try:
                readback_conn = readback_connection_factory()
                if readback_conn is connection:
                    return (
                        BootstrapOutcome.UNKNOWN,
                        BootstrapErrorCode.COMMIT_OUTCOME_UNKNOWN,
                        "回读连接与提交连接相同，提交结果仍未知，禁止盲目重做",
                        None,
                    )
                owns_readback_conn = True
            except Exception:
                return (
                    BootstrapOutcome.UNKNOWN,
                    BootstrapErrorCode.COMMIT_OUTCOME_UNKNOWN,
                    "提交阶段报错且建立独立回读连接失败，提交结果仍未知，禁止盲目重做",
                    None,
                )
        elif is_sqlite:
            if connection.in_transaction:
                return (
                    BootstrapOutcome.UNKNOWN,
                    BootstrapErrorCode.COMMIT_OUTCOME_UNKNOWN,
                    "提交阶段报错且 SQLite 事务仍未结束，提交结果仍未知，禁止盲目重做",
                    None,
                )
            readback_conn = connection
        else:
            return (
                BootstrapOutcome.UNKNOWN,
                BootstrapErrorCode.COMMIT_OUTCOME_UNKNOWN,
                "提交阶段报错且缺少独立回读连接，无法区分已提交与未提交，提交结果仍未知，禁止盲目重做",
                None,
            )

        readback_cursor = None
        snapshot: _BootstrapSnapshot | None = None
        readback_failed = False
        try:
            readback_cursor = readback_conn.cursor()
            snapshot = Prepare._read_bootstrap_snapshot(readback_cursor, lock_rows=False)
        except Exception:
            readback_failed = True
        finally:
            if readback_cursor is not None:
                try:
                    readback_cursor.close()
                except Exception as close_err:
                    readback_cleanup_error = close_err
            if owns_readback_conn and readback_conn is not None:
                try:
                    readback_conn.close()
                except Exception as close_err:
                    if readback_cleanup_error is None:
                        readback_cleanup_error = close_err

        if readback_failed or snapshot is None:
            return (
                BootstrapOutcome.UNKNOWN,
                BootstrapErrorCode.COMMIT_OUTCOME_UNKNOWN,
                "提交阶段报错且回读核验失败，提交结果仍未知，禁止盲目重做",
                readback_cleanup_error,
            )

        if Prepare._matches_expected_final(
            snapshot,
            admin_password_hash=admin_password_hash,
            default_client_secret=default_client_secret,
            member_client_secret=member_client_secret,
            origin=origin,
        ):
            return (
                BootstrapOutcome.COMMITTED,
                BootstrapErrorCode.COMMIT_CONFIRMED_AFTER_ERROR,
                "提交阶段报错，但回读确认本批首次初始化已提交，禁止重复执行",
                readback_cleanup_error,
            )
        if Prepare._matches_initial_sentinel(snapshot):
            # 只有上方已确认事务结束的 SQLite 原连接能证明同库未提交。
            if is_sqlite and readback_conn is connection:
                return (
                    BootstrapOutcome.NOT_COMMITTED,
                    BootstrapErrorCode.COMMIT_NOT_APPLIED,
                    "提交异常后已确认原事务结束且仍为初态，禁止盲目重做",
                    readback_cleanup_error,
                )
            return (
                BootstrapOutcome.UNKNOWN,
                BootstrapErrorCode.COMMIT_OUTCOME_UNKNOWN,
                "独立回读仍为初态，无法排除原事务仍在提交，禁止盲目重做",
                readback_cleanup_error,
            )
        return (
            BootstrapOutcome.UNKNOWN,
            BootstrapErrorCode.COMMIT_STATE_MISMATCH,
            "提交阶段报错，回读发现目标既非本批终态也非初始状态（仍未知/冲突），禁止重做",
            readback_cleanup_error,
        )

    @staticmethod
    def bootstrap_statements(
        dialect: str,
        *,
        admin_password_hash: str,
        default_client_secret: str,
        member_client_secret: str,
        origin: str,
    ) -> tuple[str, ...]:
        """构造指定方言的四条首次初始化 UPDATE 语句，供事务执行器与 MySQL 存储过程使用。"""
        validated_dialect = Prepare._validate_dialect(dialect)
        normalized_origin = Prepare._validate_origin(origin)
        validated_hash = Prepare._validate_password_hash(admin_password_hash)
        validated_default, validated_member = Prepare._validate_client_secrets(
            default_client_secret, member_client_secret
        )

        return Prepare._bootstrap_updates(
            validated_dialect,
            normalized_origin,
            password_sql=f"'{validated_hash}'",
            default_sql=f"'{validated_default}'",
            member_sql=f"'{validated_member}'",
        )

    @staticmethod
    def _bootstrap_updates(
        dialect: str,
        origin: str,
        *,
        password_sql: str,
        default_sql: str,
        member_sql: str,
    ) -> tuple[str, ...]:
        """执行器传入已校验字面量，存储过程只引用形参。"""
        false_lit, true_lit = Prepare._bool_literals(dialect)
        sentinel = Prepare.UNINITIALIZED_SENTINEL
        example_ids = ", ".join(str(uid) for uid in Prepare.EXAMPLE_USER_IDS)
        example_count = len(Prepare.EXAMPLE_USER_IDS)
        logo_url = f"{origin}/favicon.ico"
        config_json = json.dumps({"domain": origin}, ensure_ascii=False, separators=(",", ":"))

        admin_uninit_cross = (
            f"EXISTS (SELECT 1 FROM system_users WHERE id={Prepare.ADMIN_USER_ID} "
            f"AND status=0 AND password='{sentinel}' AND deleted={false_lit})"
        )
        examples_uninit_cross = (
            f"(SELECT COUNT(*) FROM system_users WHERE id IN ({example_ids}) "
            f"AND status=0 AND password='{sentinel}' AND deleted={false_lit}) = {example_count}"
        )
        examples_uninit_self = (
            f"(SELECT cnt FROM (SELECT COUNT(*) AS cnt FROM system_users "
            f"WHERE id IN ({example_ids}) AND status=0 AND password='{sentinel}' "
            f"AND deleted={false_lit}) guard_examples) = {example_count}"
        )
        default_uninit_cross = (
            f"EXISTS (SELECT 1 FROM system_oauth2_client WHERE client_id='default' "
            f"AND status=0 AND secret='{sentinel}' AND deleted={false_lit})"
        )
        member_uninit_cross = (
            f"EXISTS (SELECT 1 FROM system_oauth2_client WHERE client_id='member' "
            f"AND status=0 AND secret='{sentinel}' AND deleted={false_lit})"
        )
        member_uninit_self = (
            f"(SELECT cnt FROM (SELECT COUNT(*) AS cnt FROM system_oauth2_client "
            f"WHERE client_id='member' AND status=0 AND secret='{sentinel}' "
            f"AND deleted={false_lit}) guard_member) = 1"
        )
        default_activated_self = (
            f"(SELECT cnt FROM (SELECT COUNT(*) AS cnt FROM system_oauth2_client "
            f"WHERE client_id='default' AND status=1 AND secret={default_sql} "
            f"AND deleted={false_lit}) guard_default) = 1"
        )
        default_activated_cross = (
            f"EXISTS (SELECT 1 FROM system_oauth2_client WHERE client_id='default' "
            f"AND status=1 AND secret={default_sql} AND deleted={false_lit})"
        )
        member_activated_cross = (
            f"EXISTS (SELECT 1 FROM system_oauth2_client WHERE client_id='member' "
            f"AND status=1 AND secret={member_sql} AND deleted={false_lit})"
        )
        file_config_exists_cross = (
            f"EXISTS (SELECT 1 FROM infra_file_config WHERE id={Prepare.DEFAULT_FILE_CONFIG_ID} "
            f"AND storage=1 AND deleted={false_lit})"
        )

        # 按 infra_file_config -> default -> member -> admin 链式推进；
        # 必须在事务锁内配合初态、逐条影响行数与终态核验执行，示例账号保持种子禁用态无需空写。
        return (
            f"UPDATE infra_file_config SET config='{config_json}' "
            f"WHERE id={Prepare.DEFAULT_FILE_CONFIG_ID} AND storage=1 AND deleted={false_lit} "
            f"AND {admin_uninit_cross} AND {examples_uninit_cross} "
            f"AND {default_uninit_cross} AND {member_uninit_cross}",
            f"UPDATE system_oauth2_client SET secret={default_sql}, "
            f"logo='{logo_url}', status=1 "
            f"WHERE client_id='default' AND status=0 AND secret='{sentinel}' "
            f"AND deleted={false_lit} AND {file_config_exists_cross} "
            f"AND {admin_uninit_cross} AND {examples_uninit_cross} AND {member_uninit_self}",
            f"UPDATE system_oauth2_client SET secret={member_sql}, "
            f"logo='{logo_url}', status=1 "
            f"WHERE client_id='member' AND status=0 AND secret='{sentinel}' "
            f"AND deleted={false_lit} AND {file_config_exists_cross} "
            f"AND {admin_uninit_cross} AND {examples_uninit_cross} AND {default_activated_self}",
            f"UPDATE system_users SET password={password_sql}, "
            f"must_change_password={true_lit}, status=1 "
            f"WHERE id={Prepare.ADMIN_USER_ID} AND status=0 AND password='{sentinel}' "
            f"AND deleted={false_lit} AND {file_config_exists_cross} "
            f"AND {examples_uninit_self} AND {default_activated_cross} AND {member_activated_cross}",
        )

    @staticmethod
    def render_bootstrap_sql(
        dialect: str,
        *,
        admin_password_hash: str,
        default_client_secret: str,
        member_client_secret: str,
        origin: str,
    ) -> str:
        """渲染 MySQL 专用的整批事务存储过程首次激活 SQL（纯 LF）；其余方言必须使用 apply_bootstrap。"""
        validated_dialect = Prepare._validate_dialect(dialect)
        if validated_dialect != "mysql":
            raise ValueError(
                f"裸首次初始化脚本仅保留 mysql 方言，不支持 {validated_dialect!r}；"
                "其余六种方言请使用 Prepare.apply_bootstrap（或 `python docker/prepare.py bootstrap`）执行"
            )
        normalized_origin = Prepare._validate_origin(origin)
        validated_hash = Prepare._validate_password_hash(admin_password_hash)
        validated_default, validated_member = Prepare._validate_client_secrets(
            default_client_secret, member_client_secret
        )
        statements = Prepare._bootstrap_updates(
            "mysql",
            normalized_origin,
            password_sql="p_admin_hash",
            default_sql="p_default_secret",
            member_sql="p_member_secret",
        )
        sentinel = Prepare.UNINITIALIZED_SENTINEL
        example_ids = ", ".join(str(uid) for uid in Prepare.EXAMPLE_USER_IDS)
        example_count = len(Prepare.EXAMPLE_USER_IDS)
        logo_url = f"{normalized_origin}/favicon.ico"
        seed_config_json = json.dumps(
            {"domain": Prepare.DEFAULT_FILE_CONFIG_SEED_DOMAIN},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        target_config_json = json.dumps(
            {"domain": normalized_origin}, ensure_ascii=False, separators=(",", ":")
        )
        proc = f"dushan_bootstrap_{secrets.token_hex(16)}"
        receipt = f"{proc}_status"

        body_lines = [
            "    DECLARE v_file_count INT DEFAULT 0;",
            "    DECLARE v_client_count INT DEFAULT 0;",
            "    DECLARE v_admin_count INT DEFAULT 0;",
            "    DECLARE v_example_count INT DEFAULT 0;",
            "    DECLARE v_final_file INT DEFAULT 0;",
            "    DECLARE v_final_clients INT DEFAULT 0;",
            "    DECLARE v_final_admin INT DEFAULT 0;",
            "    DECLARE v_final_examples INT DEFAULT 0;",
            "    DECLARE v_committing BOOLEAN DEFAULT FALSE;",
            "    DECLARE EXIT HANDLER FOR SQLEXCEPTION",
            "    BEGIN",
            "        IF v_committing THEN",
            "            RESIGNAL;",
            "        END IF;",
            "        ROLLBACK;",
            "        SET p_committed = 0;",
            "    END;",
            "    START TRANSACTION;",
            (
                f"    SELECT COUNT(*) INTO v_file_count FROM infra_file_config "
                f"WHERE id={Prepare.DEFAULT_FILE_CONFIG_ID} AND storage=1 AND deleted=0 "
                f"AND config = CAST('{seed_config_json}' AS JSON) FOR UPDATE;"
            ),
            (
                f"    SELECT COUNT(*) INTO v_client_count FROM system_oauth2_client "
                f"WHERE client_id IN ('default', 'member') AND status=0 "
                f"AND secret='{sentinel}' AND deleted=0 FOR UPDATE;"
            ),
            (
                f"    SELECT COUNT(*) INTO v_admin_count FROM system_users "
                f"WHERE id={Prepare.ADMIN_USER_ID} AND status=0 "
                f"AND password='{sentinel}' AND deleted=0 FOR UPDATE;"
            ),
            (
                f"    SELECT COUNT(*) INTO v_example_count FROM system_users "
                f"WHERE id IN ({example_ids}) AND status=0 "
                f"AND password='{sentinel}' AND deleted=0 FOR UPDATE;"
            ),
            (
                f"    IF v_file_count != 1 OR v_client_count != 2 "
                f"OR v_admin_count != 1 OR v_example_count != {example_count} THEN"
            ),
            (
                "        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = "
                "'Bootstrap rejected: database is already initialized or in partial state';"
            ),
            "    END IF;",
        ]
        # 当目标站点源与基础种子默认域名相同时，MySQL ROW_COUNT() 对未改写列返回 0；
        # 在已持锁事务内先置空 JSON 对象再写入目标值，保证四条 UPDATE 的 ROW_COUNT() 均为 1。
        if normalized_origin == Prepare.DEFAULT_FILE_CONFIG_SEED_DOMAIN:
            body_lines.extend(
                [
                    (
                        f"    UPDATE infra_file_config SET config='{{}}' "
                        f"WHERE id={Prepare.DEFAULT_FILE_CONFIG_ID} AND storage=1 AND deleted=0;"
                    ),
                    "    IF ROW_COUNT() != 1 THEN",
                    (
                        "        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = "
                        "'Bootstrap rejected: file config transition affected unexpected rows';"
                    ),
                    "    END IF;",
                ]
            )
        for index, statement in enumerate(statements, start=1):
            body_lines.extend(
                [
                    f"    {statement};",
                    "    IF ROW_COUNT() != 1 THEN",
                    (
                        "        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = "
                        f"'Bootstrap step {index} affected unexpected row count';"
                    ),
                    "    END IF;",
                ]
            )
        body_lines.extend(
            [
                (
                    f"    SELECT COUNT(*) INTO v_final_file FROM infra_file_config "
                    f"WHERE id={Prepare.DEFAULT_FILE_CONFIG_ID} AND storage=1 AND deleted=0 "
                    f"AND config = CAST('{target_config_json}' AS JSON);"
                ),
                (
                    f"    SELECT COUNT(*) INTO v_final_clients FROM system_oauth2_client "
                    f"WHERE deleted=0 AND status=1 AND logo='{logo_url}' AND ("
                    "(client_id='default' AND secret=p_default_secret) OR "
                    "(client_id='member' AND secret=p_member_secret));"
                ),
                (
                    f"    SELECT COUNT(*) INTO v_final_admin FROM system_users "
                    f"WHERE id={Prepare.ADMIN_USER_ID} AND status=1 AND must_change_password=1 "
                    "AND password=p_admin_hash AND deleted=0;"
                ),
                (
                    f"    SELECT COUNT(*) INTO v_final_examples FROM system_users "
                    f"WHERE id IN ({example_ids}) AND status=0 "
                    f"AND password='{sentinel}' AND deleted=0;"
                ),
                (
                    f"    IF v_final_file != 1 OR v_final_clients != 2 "
                    f"OR v_final_admin != 1 OR v_final_examples != {example_count} THEN"
                ),
                (
                    "        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = "
                    "'Bootstrap rejected: final state verification failed';"
                ),
                "    END IF;",
                "    SET v_committing = TRUE;",
                "    COMMIT;",
                "    SET p_committed = 1;",
            ]
        )
        # 先确认可创建会话临时表。提交前失败由过程回滚并返回 0，先删本批过程，
        # 再由 CHECK 令遇错即停的客户端失败。提交异常则直接中止，不能执行隐式提交的 DDL。
        lines = [
            f"CREATE TEMPORARY TABLE {receipt} (committed TINYINT NOT NULL CHECK (committed = 1));",
            "DELIMITER $$",
            f"CREATE PROCEDURE {proc}(",
            "    IN p_admin_hash VARBINARY(60),",
            "    IN p_default_secret VARBINARY(128),",
            "    IN p_member_secret VARBINARY(128),",
            "    OUT p_committed TINYINT",
            ")",
            "SQL SECURITY INVOKER",
            "BEGIN",
            *body_lines,
            "END$$",
            "DELIMITER ;",
            f"CALL {proc}('{validated_hash}', '{validated_default}', '{validated_member}', @{receipt});",
            f"DROP PROCEDURE {proc};",
            f"INSERT INTO {receipt} (committed) VALUES (@{receipt});",
            f"DROP TEMPORARY TABLE {receipt};",
        ]
        return "\n".join(lines) + "\n"

    @staticmethod
    def apply_bootstrap(
        connection: Any,
        *,
        dialect: str,
        admin_password_hash: str,
        default_client_secret: str,
        member_client_secret: str,
        origin: str,
        readback_connection_factory: Callable[[], Any] | None = None,
    ) -> BootstrapResult:
        """七种方言唯一的首次激活事务执行器：加锁、核初态、逐条核行、核终态、单次提交。"""
        validated_dialect = Prepare._validate_dialect(dialect)
        normalized_origin = Prepare._validate_origin(origin)
        statements = Prepare.bootstrap_statements(
            validated_dialect,
            admin_password_hash=admin_password_hash,
            default_client_secret=default_client_secret,
            member_client_secret=member_client_secret,
            origin=normalized_origin,
        )

        is_sqlite = isinstance(connection, sqlite3.Connection)
        if isinstance(connection, _AsyncBootstrapConnectionBridge):
            is_autocommit = connection.begin(validated_dialect)
        else:
            is_autocommit = Prepare._connection_autocommit(connection, validated_dialect)
        if validated_dialect == "dm" and is_autocommit:
            raise BootstrapPreCommitError(
                "达梦首次初始化必须使用非自动提交事务连接",
                code=BootstrapErrorCode.TX_MODE_UNSUPPORTED,
                outcome=BootstrapOutcome.NOT_EXECUTED,
                retryable=False,
            )

        result = BootstrapResult(
            outcome=BootstrapOutcome.COMMITTED,
            code=BootstrapErrorCode.COMMITTED,
            dialect=validated_dialect,
            origin=normalized_origin,
            retryable=False,
        )
        committed = False
        primary_error: BaseException | None = None
        cursor = connection.cursor()
        try:
            # 1) 提交前阶段：开启事务/获取互斥锁、核对完整初态、执行四条 UPDATE 并逐条核对 rowcount==1、核对完整终态。
            #    支持 FOR UPDATE 的七种生产方言均使用行级 FOR UPDATE；SQLite 无 FOR UPDATE，在未开启事务时使用
            #    BEGIN IMMEDIATE 获取独占写意图锁（PEP-249 autocommit=False 隐式事务则由 SQLite 单写锁与哨兵条件兜底）。
            try:
                if is_sqlite:
                    if not connection.in_transaction:
                        cursor.execute("BEGIN IMMEDIATE")
                elif is_autocommit:
                    cursor.execute("BEGIN")

                initial_snapshot = Prepare._read_bootstrap_snapshot(cursor, lock_rows=not is_sqlite)
                if not Prepare._matches_initial_sentinel(initial_snapshot):
                    raise BootstrapPreCommitError(
                        "数据库已完成初始化或内置主体/文件配置状态不符，拒绝执行首次初始化",
                        code=BootstrapErrorCode.STATE_CONFLICT,
                        outcome=BootstrapOutcome.NOT_EXECUTED,
                        retryable=False,
                    )

                if (
                    normalized_origin == Prepare.DEFAULT_FILE_CONFIG_SEED_DOMAIN
                    and validated_dialect in Prepare._MYSQL_FAMILY_DIALECTS
                    and not is_sqlite
                ):
                    cursor.execute(
                        f"UPDATE infra_file_config SET config='{{}}' "
                        f"WHERE id={Prepare.DEFAULT_FILE_CONFIG_ID} AND storage=1 AND deleted=0"
                    )
                    if cursor.rowcount != 1:
                        raise BootstrapPreCommitError(
                            f"首次初始化文件配置过渡更新影响行数为 {cursor.rowcount}，预期为 1",
                            code=BootstrapErrorCode.ROWCOUNT_MISMATCH,
                            outcome=BootstrapOutcome.NOT_EXECUTED,
                            retryable=False,
                        )

                for index, statement in enumerate(statements):
                    cursor.execute(statement)
                    if cursor.rowcount != 1:
                        raise BootstrapPreCommitError(
                            f"首次初始化第 {index + 1} 条激活语句影响行数为 {cursor.rowcount}，预期为 1",
                            code=BootstrapErrorCode.ROWCOUNT_MISMATCH,
                            outcome=BootstrapOutcome.NOT_EXECUTED,
                            retryable=False,
                        )

                final_snapshot = Prepare._read_bootstrap_snapshot(cursor, lock_rows=False)
                if not Prepare._matches_expected_final(
                    final_snapshot,
                    admin_password_hash=admin_password_hash,
                    default_client_secret=default_client_secret,
                    member_client_secret=member_client_secret,
                    origin=normalized_origin,
                ):
                    raise BootstrapPreCommitError(
                        "首次初始化终态核验失败：域名、客户端或管理员记录与本批参数不一致",
                        code=BootstrapErrorCode.FINAL_STATE_MISMATCH,
                        outcome=BootstrapOutcome.NOT_EXECUTED,
                        retryable=False,
                    )
            except Exception as pre_error:
                rollback_error: BaseException | None = None
                try:
                    if is_autocommit:
                        cursor.execute("ROLLBACK")
                    else:
                        connection.rollback()
                except Exception as rb_error:
                    rollback_error = rb_error
                if rollback_error is not None:
                    rb_failed = BootstrapPreCommitError(
                        "首次初始化提交前失败且回滚失败，数据库状态未知，禁止直接重试",
                        code=BootstrapErrorCode.ROLLBACK_FAILED,
                        outcome=BootstrapOutcome.UNKNOWN,
                        retryable=False,
                    )
                    rb_failed.rollback_error = rollback_error
                    raise rb_failed from pre_error
                if isinstance(pre_error, BootstrapPreCommitError):
                    pre_error.outcome = BootstrapOutcome.ROLLED_BACK
                    raise
                wrapped = BootstrapPreCommitError(
                    "首次初始化提交前执行失败，事务已确认回滚",
                    code=BootstrapErrorCode.PRE_COMMIT_FAILED,
                    outcome=BootstrapOutcome.ROLLED_BACK,
                    retryable=True,
                )
                raise wrapped from pre_error

            # 2) 单次提交阶段：提交异常不得盲目回滚或重做，先按独立已提交视图回读再裁决。
            try:
                if is_autocommit:
                    cursor.execute("COMMIT")
                else:
                    connection.commit()
                committed = True
            except Exception as commit_error:
                (
                    rb_outcome,
                    rb_code,
                    rb_message,
                    rb_cleanup_err,
                ) = Prepare._readback_after_commit_error(
                    connection=connection,
                    is_sqlite=is_sqlite,
                    admin_password_hash=admin_password_hash,
                    default_client_secret=default_client_secret,
                    member_client_secret=member_client_secret,
                    origin=normalized_origin,
                    readback_connection_factory=readback_connection_factory,
                )
                outcome_error = BootstrapCommitOutcomeError(
                    rb_message,
                    code=rb_code,
                    outcome=rb_outcome,
                    retryable=False,
                )
                if rb_cleanup_err is not None:
                    outcome_error.cleanup_error = rb_cleanup_err
                raise outcome_error from commit_error
        except BaseException as exc:
            primary_error = exc
            raise
        finally:
            try:
                cursor.close()
            except Exception as cleanup_error:
                if committed and primary_error is None:
                    raise BootstrapPostCommitCleanupError(
                        "首次初始化已确认提交，但释放游标资源失败，请勿重复激活",
                        code=BootstrapErrorCode.POST_COMMIT_CLEANUP_FAILED,
                        primary_result=result,
                        cleanup_error=cleanup_error,
                    ) from cleanup_error
                if primary_error is not None:
                    if isinstance(primary_error, BootstrapError):
                        primary_error.cleanup_error = cleanup_error
                    primary_error.add_note(f"游标释放失败：{type(cleanup_error).__name__}")
        return result

    @staticmethod
    def _is_reparse_or_symlink(path: Path) -> bool:
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return False
        if stat.S_ISLNK(info.st_mode):
            return True
        if os.name == "nt":
            return bool(info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return False

    @staticmethod
    def _rename_staging(staging: Path, output: Path) -> None:
        # Windows 上杀毒软件或搜索索引可能短暂占用刚写入的文件句柄。
        max_attempts = 10 if sys.platform == "win32" else 1
        for attempt in range(1, max_attempts + 1):
            try:
                staging.rename(output)
                return
            except PermissionError:
                if attempt == max_attempts:
                    raise
                time.sleep(0.2)

    @staticmethod
    def prepare(output: Path, origin: str) -> None:
        root = Prepare._repo_root()
        temp_root = Path.cwd().resolve() / "Temp"
        if Prepare._is_reparse_or_symlink(temp_root):
            raise ValueError("当前工作目录的 Temp/ 不得为符号链接或联接点")
        output = output.resolve()
        if output == temp_root or not output.is_relative_to(temp_root):
            raise ValueError("生成文件必须位于当前工作目录的 Temp/ 子目录内")
        canonical = Prepare._parse_origin(origin)
        # 不指定环境变量时仍生成原有的 direct 示例。网关部署只从启动环境读取模式。
        mode = os.environ.get("NATIVE_IM_WS_MODE")
        if mode not in (None, "direct", "gateway"):
            raise ValueError("NATIVE_IM_WS_MODE 必须为 direct 或 gateway")
        if mode == "gateway" and not canonical.is_https:
            raise ValueError("NATIVE_IM_WS_MODE=gateway 要求 HTTPS origin")
        # 不覆盖既有目录，避免重生成凭据使持久数据库失联。
        if output.exists():
            raise FileExistsError(f"目标目录已存在，拒绝覆盖：{output}")
        # 生成任何敏感凭据或目录前先校验全部必需源文件，缺件时零输出。
        Prepare._resolve_mysql_sql_files(root)
        app_template = root / "dushan-backend" / "application.yaml"
        if not app_template.is_file():
            raise FileNotFoundError(f"缺少后端基础配置模板：{app_template}")
        ready_marker_script = root / "docker" / "db" / "mysql" / "mark-ready.sh"
        if not ready_marker_script.is_file():
            raise FileNotFoundError(f"缺少 MySQL 就绪标记脚本：{ready_marker_script}")

        output.parent.mkdir(parents=True, exist_ok=True)
        staging = output.parent / f".{output.name}.staging-{secrets.token_hex(8)}"
        staging.mkdir(parents=False, exist_ok=False)
        staging.chmod(0o700)
        try:
            for directory in ("secrets", "mysql-init", "bootstrap-sql", "application"):
                (staging / directory).mkdir()
            passwords = {
                name: "Aa9!" + secrets.token_hex(18)
                for name in (
                    "admin",
                    "mysql-password",
                    "mysql-root-password",
                    "redis-password",
                    "postgres-password",
                    "rabbitmq-password",
                    "minio-password",
                    "ftp-password",
                    "sftp-password",
                    "grafana-password",
                    "vendor-password",
                )
            }
            # 当前登录 VO 的密码上限为 16；保留大小写、数字和特殊字符。
            passwords["admin"] = "Aa9!" + secrets.token_urlsafe(9)
            passwords["vendor-password"] = "Aa9!" + secrets.token_hex(12)
            passwords["oauth2-default-secret"] = Prepare.generate_client_secret()
            passwords["oauth2-member-secret"] = Prepare.generate_client_secret()
            # Compose secrets 与后端 env_file 分开写入，AI 主密钥只保存在 ai.env。
            for name in Prepare.DOCKER_SECRET_FILES:
                Prepare.write(staging / "secrets" / name, passwords[name])
            ai_key = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
            Prepare.write(
                staging / "secrets/ai.env",
                f'NATIVE_AI_ACTIVE_KID=v1\nNATIVE_AI_MASTER_KEYS={{"v1":"{ai_key}"}}\n',
                mode=0o600,
            )
            Prepare.write(
                staging / "credentials.json",
                json.dumps(
                    {"admin_username": "admin", "origin": canonical.origin, **passwords}, indent=2
                ),
                mode=0o600,
            )
            acl = ""
            if mode == "gateway":
                password = secrets.token_hex(32)
                Prepare.write(staging / "secrets/im-redis", password)
                for name in ("im-token", "im-signing"):
                    Prepare.write(staging / "secrets" / name, secrets.token_hex(32))
                acl = (
                    f"user im-gateway reset on >{password} resetchannels "
                    "&dushan-ai-native:im:down:v1 +hello +subscribe +ping\n"
                )
            Prepare.write(
                staging / "redis.conf",
                "bind 0.0.0.0\nprotected-mode yes\nport 6379\ndir /data\n"
                "appendonly yes\nappendfsync everysec\nmaxmemory-policy noeviction\n"
                f"requirepass {passwords['redis-password']}\n{acl}",
            )
            Prepare.write(
                staging / "rabbitmq.conf",
                f"default_user = dushan\ndefault_pass = {passwords['rabbitmq-password']}\n"
                "default_vhost = /\n",
            )
            Prepare.write(
                staging / "minio.env",
                f"MINIO_ROOT_USER=nativeadmin\nMINIO_ROOT_PASSWORD={passwords['minio-password']}\n",
            )
            Prepare.write(
                staging / "ftp.env",
                f"FTP_USER=dushan\nFTP_PASS={passwords['ftp-password']}\n",
            )
            Prepare.write(
                staging / "sftp-users.conf",
                f"dushan:{passwords['sftp-password']}:1001:1001:upload\n",
            )
            vendor = passwords["vendor-password"]
            Prepare.write(
                staging / "tidb-init.sql",
                f"ALTER USER 'root'@'%' IDENTIFIED BY '{vendor}';\nCREATE DATABASE native;\n",
            )
            for name, values in {
                "opengauss": {
                    "GS_PASSWORD": vendor,
                    "GS_DB": "postgres",
                    "GS_USERNAME": "native",
                    "GS_HOST_AUTH_METHOD": "md5",
                },
                "oceanbase": {"OB_TENANT_PASSWORD": vendor, "OB_SYS_PASSWORD": vendor},
                "kingbase": {"DB_PASSWORD": vendor, "DB_MODE": "pg", "DB_USER": "kingbase"},
                "dameng": {"SYSDBA_PWD": vendor, "SYSAUDITOR_PWD": vendor, "SYSSSO_PWD": vendor},
            }.items():
                Prepare.write(
                    staging / f"{name}.env",
                    "".join(f"{key}={value}\n" for key, value in values.items()),
                )
            Prepare.application(root, staging, passwords, canonical.origin)
            Prepare.database(root, staging, passwords, canonical.origin)
            if output.exists():
                raise FileExistsError(f"目标目录已存在，拒绝覆盖：{output}")
            Prepare._rename_staging(staging, output)
        except BaseException:
            if staging.exists():
                shutil.rmtree(staging)
            raise
        print(
            f"已生成：{output}（未向终端输出密码）。\n"
            "安全提示：整个输出目录含敏感数据（凭据汇总、容器密钥、组件配置、环境文件、应用配置与初始化 SQL），"
            "必须限制访问，不得上传、提交或附在诊断里。\n"
            f"取用入口：凭据汇总 {output / 'credentials.json'}；"
            f"后端配置 {output / 'application' / 'application.yaml'}；"
            f"MySQL 自动初始化目录 {output / 'mysql-init'}；"
            f"MySQL 事务存储过程激活脚本 {output / 'bootstrap-sql' / 'mysql_999_deployment_credentials.sql'}；"
            "七种方言首次激活均可（其余六种必须）通过 `python docker/prepare.py bootstrap --dialect <方言>` 执行。"
        )

    @staticmethod
    def write(path: Path, text: str, mode: int = 0o644) -> None:
        path.write_text(text, encoding="utf-8", newline="\n")
        # Runtime 根目录仅属主可遍历；挂载后的文件默认允许容器非 root 用户读取。
        path.chmod(mode)

    @staticmethod
    def application(root: Path, output: Path, passwords: dict[str, str], origin: str) -> None:
        canonical = Prepare._parse_origin(origin)
        backend = root / "dushan-backend"
        config = yaml.safe_load((backend / "application.yaml").read_text(encoding="utf-8"))
        config["server"].update(host="0.0.0.0", port=48080, env="prod", reload=False)
        config["granian"]["workers"] = 1
        config["modules"]["enabled"] = [
            "framework",
            "system",
            "infra",
            "member",
            "crm",
            "im",
            "pay",
            "product",
            "trade",
            "ai",
        ]
        config["log"]["enable_file_overall"] = False
        config["banner"]["show_mascot"] = False
        config["expression"]["enabled"] = True
        config["page"]["fetch_all_enabled"] = True
        models = config["config"]["models"]
        models["database"].update(
            enabled=True,
            dynamic_enabled=True,
            id_strategy="snowflake",
            snowflake_machine_id=201,
            sources=[
                {
                    "name": "primary",
                    "role": "primary",
                    "weight": 1,
                    "pool": None,
                    "tls": None,
                    "url": f"mysql+aiomysql://dushan:{passwords['mysql-password']}@mysql:3306/dushan_native",
                }
            ],
        )
        models["cache"].update(
            enabled=True, host="redis", port=6379, password=passwords["redis-password"]
        )
        models["security"].update(enabled=True, bizlog_enabled=True)
        models["data_permission"]["enabled"] = True
        models["protection"]["enabled"] = True
        models["ai"]["enabled"] = True
        models["ip"].update(enabled=True, local_enabled=True, online_enabled=False)
        models["job"].update(enabled=True, owner_enabled=True)
        models["mq"].update(enabled=True, backend="redis", signing_secret=secrets.token_hex(32))
        if os.environ.get("NATIVE_IM_WS_MODE") is None:
            models["im"] = {"ws_mode": "direct"}
        models["pay"] = {
            "mode": "prod",
            "mock_enabled": False,
            "credentials": [],
            "callback_origin": None,
            "connect_timeout_seconds": 3,
            "read_timeout_seconds": 5,
            "write_timeout_seconds": 5,
            "pool_timeout_seconds": 2,
            "total_timeout_seconds": 12,
            "max_body_bytes": 65536,
            "max_connections": 16,
            "crypto_concurrency": 4,
            "scan_batch_size": 50,
            "lease_seconds": 60,
            "query_backoff_minutes": [1, 3, 5, 10, 30],
            "notice_backoff_minutes": [1, 5, 15, 60, 360],
        }
        models["websocket"].update(
            enabled=True, transport="local", allowed_origins=[canonical.origin]
        )
        models["system"].update(
            refresh_cookie_name="native_docker_refresh",
            default_password="Aa9!" + secrets.token_urlsafe(9),
            workload_credential=secrets.token_hex(32),
            message_signing_key=secrets.token_hex(32),
            sms_callback_token=secrets.token_hex(32),
            allowed_origins=[canonical.origin, *Prepare.DESKBASE_ORIGINS],
            refresh_cookie_secure=canonical.is_https,
        )
        models["member_auth"].update(refresh_cookie_secure=canonical.is_https)
        Prepare.write(
            output / "application" / "application.yaml",
            yaml.safe_dump(config, allow_unicode=True, sort_keys=False),
        )
        for profile in ("staging", "prod"):
            overrides: dict[str, object] = {
                "server": {"reload": False, "debug": False, "docs_enabled": profile == "staging"}
            }
            if profile == "staging":
                overrides["config"] = {"models": {"pay": {"mode": "staging"}}}
            Prepare.write(
                output / "application" / f"application-{profile}.yaml",
                yaml.safe_dump(overrides, sort_keys=False),
            )

    @staticmethod
    def database(root: Path, output: Path, passwords: dict[str, str], origin: str) -> None:
        normalized_origin = Prepare._validate_origin(origin)
        files = Prepare._resolve_mysql_sql_files(root)
        for index, path in enumerate(files):
            shutil.copyfile(path, output / "mysql-init" / f"{index:03d}_{path.name}")
        password_hash = bcrypt.hashpw(
            passwords["admin"].encode(), bcrypt.gensalt(rounds=12)
        ).decode()
        default_secret = passwords["oauth2-default-secret"]
        member_secret = passwords["oauth2-member-secret"]
        # 仅保留 MySQL 整批事务存储过程脚本（供 Docker MySQL 初始化目录与手动导入使用）；
        # 其余六种方言不生成裸激活脚本，统一经 Prepare.apply_bootstrap 执行器激活。
        mysql_bootstrap_sql = Prepare.render_bootstrap_sql(
            "mysql",
            admin_password_hash=password_hash,
            default_client_secret=default_secret,
            member_client_secret=member_secret,
            origin=normalized_origin,
        )
        Prepare.write(
            output / "bootstrap-sql" / "mysql_999_deployment_credentials.sql",
            mysql_bootstrap_sql,
            mode=0o600,
        )
        Prepare.write(
            output / "mysql-init" / "999_deployment_credentials.sql",
            mysql_bootstrap_sql,
        )
        ready_target = output / "mysql-init" / "zzz-ready.sh"
        shutil.copyfile(root / "docker" / "db" / "mysql" / "mark-ready.sh", ready_target)
        ready_target.chmod(0o755)

    @staticmethod
    def _register_backend_dialects() -> None:
        from sqlalchemy.dialects import registry

        backend_dir = str(Prepare._repo_root() / "dushan-backend")
        if backend_dir not in sys.path:
            sys.path.insert(0, backend_dir)
        registry.register(
            "kingbase.asyncpg",
            "framework.starter_database.dialects.kingbase_asyncpg_dialect",
            "KingbaseAsyncpgDialect",
        )
        registry.register(
            "dm.dushan_async",
            "framework.starter_database.dialects.dm_async_dialect",
            "DmAsyncDialect",
        )
        registry.register(
            "oceanbase.aiomysql",
            "framework.starter_database.dialects.oceanbase_aiomysql_dialect",
            "OceanBaseAiomysqlDialect",
        )

    @staticmethod
    def _resolve_bootstrap_db_url(dialect: str, environ: Mapping[str, str]) -> Any:
        """从环境变量解析首次激活数据库连接 URL，口令严禁出现在命令行参数中。"""
        from sqlalchemy.engine import URL, make_url
        from sqlalchemy.exc import ArgumentError

        validated_dialect = Prepare._validate_dialect(dialect)
        expected_driver = Prepare.DIALECT_DRIVER_NAMES[validated_dialect]
        discrete_keys = (
            "DUSHAN_BOOTSTRAP_DB_HOST",
            "DUSHAN_BOOTSTRAP_DB_PORT",
            "DUSHAN_BOOTSTRAP_DB_USER",
            "DUSHAN_BOOTSTRAP_DB_PASSWORD",
            "DUSHAN_BOOTSTRAP_DB_NAME",
        )
        has_url = "DUSHAN_BOOTSTRAP_DB_URL" in environ
        present_discrete = [key for key in discrete_keys if key in environ]
        if has_url and present_discrete:
            raise ValueError(
                "DUSHAN_BOOTSTRAP_DB_URL 与分项变量 DUSHAN_BOOTSTRAP_DB_* 不得同时设置"
            )
        if has_url:
            try:
                raw_url = environ["DUSHAN_BOOTSTRAP_DB_URL"].strip()
                db_url = make_url(raw_url)
                # SQLAlchemy 会丢弃空值并将重复键合并，须与原始查询项逐一对应。
                query = urlsplit(raw_url, allow_fragments=False).query
                pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True)
            except (ArgumentError, ValueError):
                raise ValueError("环境变量 DUSHAN_BOOTSTRAP_DB_URL 格式无效") from None
            if len(pairs) != len(db_url.query) or any(not value.strip() for _, value in pairs):
                raise ValueError("连接选项不能重复或为空")
            if db_url.drivername != expected_driver:
                raise ValueError(f"指定方言要求连接驱动 {expected_driver}")
            # 驱动会用查询项覆盖解析出的目标和事务参数，仅开放连接编码、超时与 TLS 选项。
            if validated_dialect in Prepare._MYSQL_FAMILY_DIALECTS:
                allowed = {
                    "charset",
                    "connect_timeout",
                    "ssl_ca",
                    "ssl_cert",
                    "ssl_key",
                    "ssl_check_hostname",
                }
            elif validated_dialect == "dm":
                allowed = {"login_timeout"}
            else:
                allowed = {"ssl", "timeout", "command_timeout"}
            if db_url.query.keys() - allowed:
                raise ValueError("首次激活 URL 含不支持的连接选项")
        else:
            if not present_discrete:
                raise ValueError(
                    "缺少数据库连接环境变量，请设置 DUSHAN_BOOTSTRAP_DB_URL 或分项连接变量"
                )
            required = discrete_keys[:-1] if validated_dialect == "dm" else discrete_keys
            if any(key not in environ for key in required):
                raise ValueError("缺少必需的数据库连接环境变量")
            try:
                port = int(environ["DUSHAN_BOOTSTRAP_DB_PORT"])
            except ValueError:
                raise ValueError("DUSHAN_BOOTSTRAP_DB_PORT 必须是 1～65535 的整数") from None
            database = None
            if "DUSHAN_BOOTSTRAP_DB_NAME" in environ:
                database = environ["DUSHAN_BOOTSTRAP_DB_NAME"].strip()
            db_url = URL.create(
                drivername=expected_driver,
                username=environ["DUSHAN_BOOTSTRAP_DB_USER"].strip(),
                password=environ["DUSHAN_BOOTSTRAP_DB_PASSWORD"],
                host=environ["DUSHAN_BOOTSTRAP_DB_HOST"].strip(),
                port=port,
                database=database,
            )

        if db_url.host is None or not db_url.host.strip():
            raise ValueError("DUSHAN_BOOTSTRAP_DB_HOST 不能为空")
        if db_url.username is None or not db_url.username.strip():
            raise ValueError("DUSHAN_BOOTSTRAP_DB_USER 不能为空")
        if db_url.password is None or db_url.password == "":
            raise ValueError("DUSHAN_BOOTSTRAP_DB_PASSWORD 不能为空")
        if db_url.port is None or not 1 <= db_url.port <= 65535:
            raise ValueError("DUSHAN_BOOTSTRAP_DB_PORT 必须是 1～65535 的整数")
        if db_url.database is None or not db_url.database.strip():
            if validated_dialect != "dm":
                raise ValueError("DUSHAN_BOOTSTRAP_DB_NAME 不能为空")
            db_url = db_url._replace(database=None)
        return db_url

    @staticmethod
    def _bootstrap_driver_options(db_url: Any, environ: Mapping[str, str]) -> dict[str, Any]:
        """把已核对过名称和唯一性的 URL 选项转换为驱动所需的类型。"""
        from sqlalchemy.exc import NoSuchModuleError
        from sqlalchemy.util import asbool

        from framework.common.exception.exceptions.configuration_exception import (
            ConfigurationException,
        )
        from framework.starter_database.config.database_tls_settings import DatabaseTlsSettings
        from framework.starter_database.connection.connection_factory import ConnectionFactory

        query = db_url.query
        options: dict[str, Any] = {}
        if "charset" in query:
            options["charset"] = query["charset"]
        try:
            if "ssl_check_hostname" in query and not asbool(query["ssl_check_hostname"]):
                raise ValueError("TLS 必须校验主机名")
            if "ssl" in query and query["ssl"].lower() != "verify-full":
                raise ValueError("TLS 必须校验证书和主机名")
            dialect = db_url.get_dialect(_is_async=True)
            for key in ("connect_timeout", "timeout", "command_timeout", "login_timeout"):
                if key in query:
                    timeouts = ConnectionFactory.driver_connect_args(dialect, float(query[key]))
                    options[key] = timeouts["timeout" if key == "command_timeout" else key]
            if dialect.driver == "asyncpg" and "ssl" in query:
                # 证书环境变量均可选，未设置时使用系统 CA，不加载客户端证书。
                options["ssl"] = DatabaseTlsSettings(
                    ca_file=environ.get("PGSSLROOTCERT"),
                    certificate_file=environ.get("PGSSLCERT"),
                    private_key_file=environ.get("PGSSLKEY"),
                ).create_context()
            elif query.keys() & {"ssl_check_hostname", "ssl_ca", "ssl_cert", "ssl_key"}:
                options["ssl"] = DatabaseTlsSettings(
                    ca_file=query.get("ssl_ca"),
                    certificate_file=query.get("ssl_cert"),
                    private_key_file=query.get("ssl_key"),
                ).create_context()
        except (ConfigurationException, ImportError, NoSuchModuleError, OSError, ValueError):
            raise ValueError("首次激活数据库驱动或连接选项无效") from None
        return options

    @staticmethod
    def _load_bootstrap_credentials(credentials_file: Path) -> dict[str, str]:
        if not credentials_file.is_file():
            raise FileNotFoundError("缺少首次激活凭据文件")
        raw = json.loads(credentials_file.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("凭据文件必须为 JSON 对象")
        required = ("admin", "oauth2-default-secret", "oauth2-member-secret", "origin")
        missing = [key for key in required if key not in raw or not isinstance(raw[key], str)]
        if missing:
            raise ValueError(f"凭据文件缺少必需字段：{missing}")
        admin_password = raw["admin"]
        if not admin_password:
            raise ValueError("凭据文件中的 admin 密码不能为空")
        return {
            "admin": admin_password,
            "oauth2-default-secret": raw["oauth2-default-secret"],
            "oauth2-member-secret": raw["oauth2-member-secret"],
            "origin": raw["origin"],
        }

    @staticmethod
    def _create_bootstrap_engine(dialect: str, db_url: Any, **connect_args: Any) -> Any:
        from sqlalchemy.ext.asyncio import create_async_engine

        if dialect in Prepare._MYSQL_FAMILY_DIALECTS:
            connect_args["autocommit"] = False
        elif dialect == "dm":
            connect_args.update(connection_timeout=10, autoCommit=False)
        return create_async_engine(db_url, hide_parameters=True, connect_args=connect_args)

    @staticmethod
    def run_bootstrap_cli(
        *,
        dialect: str,
        credentials_file: Path,
        environ: Mapping[str, str] = os.environ,
    ) -> BootstrapResult:
        """CLI 执行入口：从环境变量读连接参数、从凭据文件读初始凭据，经 apply_bootstrap 激活。"""
        try:
            validated_dialect = Prepare._validate_dialect(dialect)
            db_url = Prepare._resolve_bootstrap_db_url(validated_dialect, environ)
            Prepare._register_backend_dialects()
            connect_args: dict[str, Any] = {}
            if db_url.query:
                connect_args = Prepare._bootstrap_driver_options(db_url, environ)
                db_url = db_url.set(query={})
        except ValueError:
            raise BootstrapPreCommitError(
                "首次激活数据库连接配置无效",
                code=BootstrapErrorCode.INVALID_DB_URL,
                outcome=BootstrapOutcome.NOT_EXECUTED,
                retryable=False,
            ) from None

        try:
            creds = Prepare._load_bootstrap_credentials(credentials_file)
            origin = Prepare._validate_origin(creds["origin"])
            default_secret, member_secret = Prepare._validate_client_secrets(
                creds["oauth2-default-secret"], creds["oauth2-member-secret"]
            )
            admin_hash = bcrypt.hashpw(
                creds["admin"].encode("utf-8"), bcrypt.gensalt(rounds=12)
            ).decode("utf-8")
        except (OSError, ValueError, RecursionError):
            raise BootstrapPreCommitError(
                "首次激活凭据无法读取或内容无效",
                code=BootstrapErrorCode.INVALID_CREDENTIALS,
                outcome=BootstrapOutcome.NOT_EXECUTED,
                retryable=False,
            ) from None

        async def _execute() -> BootstrapResult:
            engine = None
            loop = asyncio.get_running_loop()
            committed_result: BootstrapResult | None = None
            primary_error: BaseException | None = None
            tx_conn: Any = None
            try:
                try:
                    engine = Prepare._create_bootstrap_engine(
                        validated_dialect, db_url, **connect_args
                    )
                    tx_conn = await engine.connect()
                except Exception:
                    raise BootstrapPreCommitError(
                        "无法建立首次激活数据库连接",
                        code=BootstrapErrorCode.CONNECTION_FAILED,
                        outcome=BootstrapOutcome.NOT_EXECUTED,
                        retryable=False,
                    ) from None
                bridge = _AsyncBootstrapConnectionBridge(tx_conn, loop)

                def _open_readback() -> _AsyncBootstrapConnectionBridge:
                    async def _connect_readback() -> Any:
                        return await engine.connect()

                    rb_conn = asyncio.run_coroutine_threadsafe(_connect_readback(), loop).result()
                    return _AsyncBootstrapConnectionBridge(rb_conn, loop)

                committed_result = await asyncio.to_thread(
                    Prepare.apply_bootstrap,
                    bridge,
                    dialect=validated_dialect,
                    admin_password_hash=admin_hash,
                    default_client_secret=default_secret,
                    member_client_secret=member_secret,
                    origin=origin,
                    readback_connection_factory=_open_readback,
                )
            except BaseException as exc:
                primary_error = exc
                if isinstance(exc, BootstrapError):
                    raise exc from None
                raise
            finally:
                cleanup_error: BaseException | None = None
                if tx_conn is not None:
                    try:
                        await tx_conn.close()
                    except Exception as err:
                        cleanup_error = err
                if engine is not None:
                    try:
                        await engine.dispose()
                    except Exception as err:
                        if cleanup_error is None:
                            cleanup_error = err
                if cleanup_error is not None:
                    if committed_result is not None and primary_error is None:
                        raise BootstrapPostCommitCleanupError(
                            "首次初始化已确认提交，但释放数据库连接或引擎失败，请勿重复激活",
                            code=BootstrapErrorCode.POST_COMMIT_CLEANUP_FAILED,
                            primary_result=committed_result,
                            cleanup_error=cleanup_error,
                        ) from None
                    if primary_error is not None:
                        if isinstance(primary_error, BootstrapError):
                            primary_error.cleanup_error = cleanup_error
                        primary_error.add_note("连接释放失败")
            assert committed_result is not None
            return committed_result

        return asyncio.run(_execute())

    @staticmethod
    def main(argv: list[str] | None = None) -> int:
        raw_args = list(sys.argv[1:] if argv is None else argv)
        if raw_args and raw_args[0] == "bootstrap":
            parser = _PrepareArgumentParser(
                prog="prepare.py bootstrap",
                allow_abbrev=False,
                description=(
                    "在单一事务内执行七方言首次激活（连接参数从环境变量 DUSHAN_BOOTSTRAP_DB_URL "
                    "或 DUSHAN_BOOTSTRAP_DB_HOST/PORT/USER/PASSWORD[/NAME] 读取，口令不得出现在命令行）"
                ),
            )
            parser.add_argument(
                "--dialect",
                required=True,
                choices=Prepare.SUPPORTED_DIALECTS,
                help="目标数据库方言",
            )
            parser.add_argument(
                "--credentials-file",
                type=Path,
                default=Path.cwd() / "Temp" / "docker-runtime" / "credentials.json",
                help="由 prepare.py 生成的 credentials.json 路径",
            )
            arguments = parser.parse_args(raw_args[1:])
            try:
                result = Prepare.run_bootstrap_cli(
                    dialect=arguments.dialect,
                    credentials_file=arguments.credentials_file,
                )
            except BootstrapError as error:
                print(
                    f"首次初始化失败：code={error.code.value} outcome={error.outcome.value} "
                    f"retryable={str(error.retryable).lower()} "
                    f"cleanup_failed={str(error.cleanup_error is not None).lower()}",
                    file=sys.stderr,
                )
                return 1
            print(
                f"首次初始化已提交：dialect={result.dialect} origin={result.origin} "
                f"code={result.code.value} outcome={result.outcome.value}"
            )
            return 0

        parser = _PrepareArgumentParser(
            prog="prepare.py",
            allow_abbrev=False,
            description=(
                "准备 Native Docker 配置与凭据（不启动容器）；"
                "首次激活数据库请运行 `prepare.py bootstrap --help`"
            ),
        )
        parser.add_argument("--output", type=Path, default=Path.cwd() / "Temp" / "docker-runtime")
        parser.add_argument(
            "--origin", type=Prepare._validate_origin, default="http://localhost:18080"
        )
        arguments = parser.parse_args(raw_args)
        Prepare.prepare(arguments.output, arguments.origin)
        return 0


if __name__ == "__main__":
    raise SystemExit(Prepare.main())

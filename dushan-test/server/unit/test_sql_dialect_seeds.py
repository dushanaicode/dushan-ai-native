import asyncio
import importlib.util
import inspect
import json
import logging
import os
import re
import secrets
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import asyncpg
import bcrypt
import pymysql
import pytest
import yaml
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from pymysql.constants import CLIENT
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError as SaIntegrityError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import bind_application_database, owned_mysql_checkout
from fixtures.release_sql import DEFAULT_MODULES, RELEASE_SQL_FILES, TABLE_COUNTS
from fixtures.resource_ownership import (
    ExclusiveResourceLock,
    build_isolated_database_name,
    load_multidb_targets,
    owned_mysql_database,
    quote_database_identifier,
    verify_live_mysql,
)
from framework.common.exception import GlobalErrorCodeConstants
from framework.starter_database.ddl.ddl_cli import DdlCli
from framework.starter_database.ddl.ddl_exporter import DdlExporter
from framework.starter_database.model.base import Base
from framework.starter_security.public import PasswordEncoder
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from module_system.controller.admin.oauth2.oauth2_client_controller import (
    Oauth2ClientController,
    oauth2_client_controller,
)
from module_system.controller.admin.oauth2.vo.client.oauth2_client_save_req_vo import (
    OAuth2ClientSaveReqVO,
)
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.permission.role_code_enum import RoleCodeEnum
from module_system.service.permission.system_access_policy_service_impl import (
    SystemAccessPolicyServiceImpl,
)
from server.starter_server import StarterServer


def _check_seed(matches: bool, dialect: str, step: str) -> None:
    """只向失败报告传递判断结果，避免 pytest 展开脚本、整行或响应。"""
    if not matches:
        raise AssertionError(f"{dialect} step={step} code=MISMATCH")


@contextmanager
def _private_sql_output():
    # hide_parameters 不会遮住脚本里的字面量。
    with (
        redirect_stdout(StringIO()),
        redirect_stderr(StringIO()),
        patch.object(logging.getLogger("sqlalchemy.engine.Engine"), "disabled", True),
    ):
        yield


async def _execute_seed(operation, dialect: str, step: str):
    with _private_sql_output():
        try:
            return await operation
        except (SQLAlchemyError, pymysql.MySQLError, asyncpg.PostgresError, asyncpg.InterfaceError):
            failure = AssertionError(f"{dialect} step={step} code=DRIVER_ERROR")
    raise failure


def _activate_seed(prepare, connection, *, dialect: str, **values):
    __tracebackhide__ = True
    with _private_sql_output():
        try:
            return prepare.apply_bootstrap(connection, dialect=dialect, **values)
        except (RuntimeError, ValueError, SQLAlchemyError, pymysql.MySQLError, sqlite3.Error):
            failure = AssertionError(f"{dialect} step=activate code=BOOTSTRAP_FAILED")
    raise failure


def _check_bootstrap_conflict(module, error, dialect: str) -> None:
    __tracebackhide__ = True
    _check_seed(
        isinstance(error, module.BootstrapPreCommitError)
        and error.code == module.BootstrapErrorCode.STATE_CONFLICT
        and error.outcome == module.BootstrapOutcome.ROLLED_BACK
        and error.retryable is False,
        dialect,
        "replay-conflict",
    )


def _prepare_seed(prepare, output: Path, origin: str) -> None:
    __tracebackhide__ = True
    try:
        prepare.prepare(output, origin)
        return
    except (ValueError, RuntimeError, OSError):
        failure = AssertionError("mysql step=prepare code=GENERATION_FAILED")
    raise failure


def _load_docker_prepare_module():
    """加载部署初始化脚本模块对象。"""
    root = Path(__file__).resolve().parents[3]
    spec = importlib.util.spec_from_file_location(
        "docker_prepare_module", root / "docker/prepare.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_docker_prepare():
    """加载部署初始化脚本主类。"""
    return _load_docker_prepare_module().Prepare


def _unquote_identifier(identifier: str) -> str:
    value = identifier.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("`", '"'):
        return value[1:-1]
    return value


def _split_top_level_commas(text: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    quote: str | None = None
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if quote is not None:
            current.append(char)
            if char == quote:
                if quote == "'" and index + 1 < length and text[index + 1] == "'":
                    current.append(text[index + 1])
                    index += 1
                else:
                    quote = None
            elif char == "\\" and quote == "'" and index + 1 < length:
                current.append(text[index + 1])
                index += 1
        elif char in ("'", '"', "`"):
            quote = char
            current.append(char)
        elif char == "(":
            depth += 1
            current.append(char)
        elif char == ")":
            depth -= 1
            current.append(char)
        elif char == "," and depth == 0:
            item = "".join(current).strip()
            if item:
                parts.append(item)
            current = []
        else:
            current.append(char)
        index += 1
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def _normalize_ddl_type(spec: str) -> str:
    __tracebackhide__ = True
    cleaned = spec.strip()
    replacements = (
        (r"^TIMESTAMP WITHOUT TIME ZONE\b", "DATETIME"),
        (r"^DOUBLE PRECISION\b", "FLOAT"),
        (r"^BIGSERIAL\b", "BIGINT"),
        (r"^SERIAL\b", "INTEGER"),
        (r"^VARCHAR2\((\d+)\s+CHAR\)", r"VARCHAR(\1)"),
        (r"^NVARCHAR\((\d+)\)", r"VARCHAR(\1)"),
        (r"^TINYINT\b", "SMALLINT"),
        (r"^BOOLEAN\b", "BOOL"),
        (r"^CLOB\b", "TEXT"),
        (r"^LONGTEXT\b", "TEXT"),
        (r"^MEDIUMTEXT\b", "TEXT"),
        (r"^BYTEA\b", "BLOB"),
        (r"^LONGBLOB\b", "BLOB"),
        (r"^JSONB\b", "JSON"),
        (r"^INT\b", "INTEGER"),
    )
    for pattern, repl in replacements:
        cleaned = re.sub(pattern, repl, cleaned)
    matched = re.match(r"^([A-Z]+(?:\(\d+(?:,\s*\d+)?\))?)", cleaned)
    _check_seed(matched is not None, "sql", "COLUMN_TYPE")
    return matched.group(1)


def _extract_generated_expression(spec: str) -> str | None:
    """提取并归一化 GENERATED ALWAYS AS (...) 生成列表达式，用于跨七库等价校验。"""
    __tracebackhide__ = True
    marker = re.search(r"\bGENERATED\s+ALWAYS\s+AS\s*\(", spec, re.IGNORECASE)
    if marker is None:
        return None
    start = marker.end()
    depth = 1
    index = start
    length = len(spec)
    while index < length and depth > 0:
        char = spec[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        index += 1
    _check_seed(depth == 0, "sql", "GENERATED_EXPRESSION")
    expr = spec[start : index - 1].strip()
    expr = expr.replace("`", "").replace('"', "")
    expr = re.sub(r"\bfalse\b", "0", expr, flags=re.IGNORECASE)
    expr = re.sub(r"\btrue\b", "1", expr, flags=re.IGNORECASE)
    expr = re.sub(r"\s+", " ", expr).strip()
    return expr


def _parse_logical_ddl(sql_text: str, dialect: str) -> dict[str, dict]:
    __tracebackhide__ = True
    tables: dict[str, dict] = {}
    for match in re.finditer(r'CREATE TABLE ([\w`"]+) \(\n(.*?)\n\)[^;]*;', sql_text, re.DOTALL):
        table_name = _unquote_identifier(match.group(1))
        body = match.group(2)
        columns: list[tuple] = []
        primary_key: tuple[str, ...] = ()
        foreign_keys: set[tuple] = set()
        uniques: set[tuple] = set()
        checks: set[str] = set()
        for entry in _split_top_level_commas(body):
            if entry.startswith("PRIMARY KEY"):
                inner = re.search(r"\((.*?)\)", entry)
                _check_seed(inner is not None, "sql", "PRIMARY_KEY")
                primary_key = tuple(_unquote_identifier(col) for col in inner.group(1).split(","))
            elif entry.startswith("CONSTRAINT ") and " FOREIGN KEY" in entry:
                fk_match = re.match(
                    r'CONSTRAINT ([\w`"]+) FOREIGN KEY\s*\((.*?)\)\s*REFERENCES ([\w`"]+)\s*\((.*?)\)',
                    entry,
                )
                _check_seed(fk_match is not None, "sql", "FOREIGN_KEY")
                foreign_keys.add(
                    (
                        _unquote_identifier(fk_match.group(1)),
                        tuple(_unquote_identifier(col) for col in fk_match.group(2).split(",")),
                        _unquote_identifier(fk_match.group(3)),
                        tuple(_unquote_identifier(col) for col in fk_match.group(4).split(",")),
                    )
                )
            elif entry.startswith("CONSTRAINT ") and " UNIQUE " in entry:
                uniq_match = re.match(r'CONSTRAINT ([\w`"]+) UNIQUE\s*\((.*?)\)', entry)
                _check_seed(uniq_match is not None, "sql", "UNIQUE")
                cname = _unquote_identifier(uniq_match.group(1))
                ucols = tuple(_unquote_identifier(col) for col in uniq_match.group(2).split(","))
                if cname == f"{table_name}_" + "_".join(ucols) + "_key":
                    cname = "<anonymous>"
                uniques.add((cname, ucols))
            elif entry.startswith(("CONSTRAINT ck_pd_", "CONSTRAINT ck_tr_", "CONSTRAINT ck_ai_")):
                prefix = {"product": "pd", "trade": "tr", "ai": "ai"}[table_name.split("_", 1)[0]]
                assert re.fullmatch(rf"CONSTRAINT ck_{prefix}_\w+ CHECK \(.+\)", entry)
                checks.add(entry)
            elif entry.startswith("CONSTRAINT ck_im_config_id CHECK "):
                assert table_name == "im_config" and entry.endswith("(id = 10500000020001)")
            elif entry.startswith("UNIQUE "):
                uniq_match = re.match(r"UNIQUE\s*\((.*?)\)", entry)
                _check_seed(uniq_match is not None, "sql", "UNIQUE")
                uniques.add(
                    (
                        "<anonymous>",
                        tuple(_unquote_identifier(col) for col in uniq_match.group(1).split(",")),
                    )
                )
            else:
                col_match = re.match(r'^([`"]?[\w]+[`"]?)\s+(.*)$', entry, re.DOTALL)
                _check_seed(col_match is not None, "sql", "COLUMN")
                col_name = _unquote_identifier(col_match.group(1))
                spec = re.sub(r"COMMENT\s+'(?:''|[^'])*'", "", col_match.group(2))
                col_type = _normalize_ddl_type(spec)
                if dialect == "dm" and col_type == "SMALLINT":
                    col_type = "SMALLINT_OR_BOOL"
                generated_expr = _extract_generated_expression(spec)
                is_identity = (
                    "AUTO_INCREMENT" in spec
                    or "BIGSERIAL" in spec
                    or "GENERATED BY DEFAULT AS IDENTITY" in spec
                    or "IDENTITY(" in spec
                )
                not_null = "NOT NULL" in spec or is_identity
                spec_no_identity = spec.replace("GENERATED BY DEFAULT AS IDENTITY", "")
                default_match = re.search(r"\bDEFAULT\s+([^\s,]+)", spec_no_identity)
                default_val: str | None = None
                if default_match is not None:
                    raw_default = default_match.group(1).lower()
                    if raw_default in ("false", "0"):
                        default_val = "0"
                    elif raw_default in ("true", "1"):
                        default_val = "1"
                    elif raw_default in ("(json_object())", "'{}'"):
                        default_val = "{}"
                    else:
                        default_val = raw_default
                columns.append(
                    (col_name, col_type, not_null, generated_expr, is_identity, default_val)
                )
        tables[table_name] = {
            "columns": columns,
            "primary_key": primary_key,
            "foreign_keys": foreign_keys,
            "uniques": uniques,
            "checks": checks,
            "indexes": set(),
        }
    for idx_match in re.finditer(
        r'^CREATE (UNIQUE )?INDEX ([\w`"]+) ON ([\w`"]+) \((.*)\);$', sql_text, re.MULTILINE
    ):
        is_unique = bool(idx_match.group(1))
        idx_name = _unquote_identifier(idx_match.group(2))
        table_name = _unquote_identifier(idx_match.group(3))
        parts = _split_top_level_commas(idx_match.group(4))
        if is_unique and dialect == "dm" and parts and parts[-1].startswith("CASE WHEN "):
            tables[table_name]["uniques"].add(
                (idx_name, tuple(_unquote_identifier(col) for col in parts[:-1]))
            )
        elif is_unique:
            tables[table_name]["uniques"].add(
                (idx_name, tuple(_unquote_identifier(col) for col in parts))
            )
        else:
            tables[table_name]["indexes"].add(
                (idx_name, tuple(_unquote_identifier(col) for col in parts))
            )
    return tables


def _parse_sql_literal(raw: str):
    token = raw.strip()
    upper = token.upper()
    if upper == "NULL":
        return None
    if upper in ("TRUE", "B'1'"):
        return True
    if upper in ("FALSE", "B'0'"):
        return False
    if token.startswith("'") and token.endswith("'"):
        inner = token[1:-1]
        return inner.replace("''", "'").replace(r"\'", "'").replace(r"\\", "\\")
    if re.fullmatch(r"-?\d+", token):
        return int(token)
    return token


def _parse_insert_rows(sql_text: str, table_name: str) -> list[dict]:
    """解析指定表的 INSERT 语句为列名到字面量值的字典列表。"""
    __tracebackhide__ = True
    # 将按固定 ID 补缺的单行 SELECT 还原为同一套 VALUES 字面量供合同核对。
    sql_text = re.sub(
        rf"\nSELECT (\d+), (.+?)(?: FROM DUAL)?\n"
        rf"WHERE NOT EXISTS \(SELECT 1 FROM {re.escape(table_name)} WHERE id = \1\);",
        r" VALUES (\1, \2);",
        sql_text,
    )
    pattern = re.compile(
        rf"INSERT\s+(?:IGNORE\s+)?INTO\s+[`\"]?{re.escape(table_name)}[`\"]?\s*\(([^)]+)\)\s*VALUES\s*(.+?);",
        re.IGNORECASE | re.DOTALL,
    )
    rows: list[dict] = []
    for match in pattern.finditer(sql_text):
        columns = [_unquote_identifier(col) for col in match.group(1).split(",")]
        values_section = match.group(2)
        in_string = False
        depth = 0
        tuple_start: int | None = None
        index = 0
        length = len(values_section)
        while index < length:
            char = values_section[index]
            if in_string:
                if char == "\\":
                    index += 1
                elif char == "'":
                    if index + 1 < length and values_section[index + 1] == "'":
                        index += 1
                    else:
                        in_string = False
            elif char == "'":
                in_string = True
            elif char == "(":
                if depth == 0:
                    tuple_start = index + 1
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0 and tuple_start is not None:
                    raw_fields = _split_top_level_commas(values_section[tuple_start:index])
                    _check_seed(len(raw_fields) == len(columns), "sql", "FIELD_COUNT")
                    rows.append(
                        {
                            column: _parse_sql_literal(raw_value)
                            for column, raw_value in zip(columns, raw_fields)
                        }
                    )
                    tuple_start = None
            index += 1
    return rows


def _split_sql_statements(source: str) -> list[str]:
    """分割发布 SQL 语句，保留字符串与注释中的分号。"""
    __tracebackhide__ = True
    statements: list[str] = []
    start = 0
    for token in re.finditer(
        r"'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"|--[^\n]*|/\*.*?\*/|;", source, re.DOTALL
    ):
        if token.group() == ";":
            stmt = source[start : token.start()].strip()
            if stmt:
                statements.append(stmt)
            start = token.end()
    _check_seed(not source[start:].strip(), "sql", "UNTERMINATED_SQL")
    return statements


def _split_mysql_delimited_statements(source: str) -> list[str]:
    """解析含 DELIMITER 切换的 MySQL 存储过程脚本，拆分为可逐条执行的 SQL 语句。"""
    __tracebackhide__ = True
    delimiter = ";"
    statements: list[str] = []
    buffer: list[str] = []
    for raw_line in source.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        if stripped.upper().startswith("DELIMITER "):
            _check_seed(not buffer, "mysql", "DELIMITER")
            delimiter = stripped.split(None, 1)[1].strip()
            continue
        if stripped.endswith(delimiter):
            head = raw_line.rstrip()[: -len(delimiter)]
            if head.strip():
                buffer.append(head)
            statement = "\n".join(buffer).strip()
            if statement:
                statements.append(statement)
            buffer.clear()
        else:
            buffer.append(raw_line)
    _check_seed(not buffer, "mysql", "UNTERMINATED_SQL")
    return statements


def _mysql_bootstrap_batch(script: str) -> tuple[str, list[str]]:
    """只接受同批次的建表、建过程、调用、删过程、写回执、删表，执行前核对。"""
    __tracebackhide__ = True
    statements = _split_mysql_delimited_statements(script)
    _check_seed(len(statements) == 6, "mysql", "batch-size")
    create, definition, call, drop, insert, cleanup = statements
    match = re.match(r"CREATE PROCEDURE (dushan_bootstrap_[0-9a-f]{32})\(", definition)
    _check_seed(match is not None, "mysql", "procedure-name")
    proc = match[1]
    receipt = f"{proc}_status"
    _check_seed(
        create
        == f"CREATE TEMPORARY TABLE {receipt} (committed TINYINT NOT NULL CHECK (committed = 1))",
        "mysql",
        "receipt-constraint",
    )
    _check_seed(
        "SQL SECURITY INVOKER" in definition
        and not re.search(r"\b(DROP|CALL)\b", definition, re.I),
        "mysql",
        "procedure-scope",
    )
    args = re.fullmatch(rf"CALL {proc}\('([^']+)', '([^']+)', '([^']+)', @{receipt}\)", call)
    _check_seed(args is not None, "mysql", "procedure-call")
    _check_seed(
        all(value not in definition for value in args.groups()), "mysql", "procedure-inputs"
    )
    _check_seed(drop == f"DROP PROCEDURE {proc}", "mysql", "procedure-drop")
    _check_seed(
        insert == f"INSERT INTO {receipt} (committed) VALUES (@{receipt})",
        "mysql",
        "receipt-write",
    )
    _check_seed(cleanup == f"DROP TEMPORARY TABLE {receipt}", "mysql", "receipt-drop")
    return proc, statements


def _check_mysql_replay(cursor, script: str, other_script: str) -> None:
    __tracebackhide__ = True
    proc, batch = _mysql_bootstrap_batch(script)
    other, pending = _mysql_bootstrap_batch(other_script)
    _check_seed(proc != other, "mysql", "batch-identity")

    def routines():
        cursor.execute(
            "SELECT ROUTINE_NAME, ROUTINE_DEFINITION FROM information_schema.routines "
            "WHERE ROUTINE_SCHEMA=DATABASE() AND ROUTINE_TYPE='PROCEDURE' AND ROUTINE_NAME IN (%s, %s)",
            (proc, other),
        )
        return cursor.fetchall()

    # 另一批停在调用前，过程随隔离库回收，临时表随会话回收。
    for statement in pending[:2]:
        cursor.execute(statement)
    cursor.execute(f"INSERT INTO {other}_status (committed) VALUES (1)")
    before = routines()
    _check_seed(
        len(before) == 1 and before[0][0] == other and bool(before[0][1]),
        "mysql",
        "pending-procedure",
    )
    for statement in batch[:4]:
        cursor.execute(statement)
    # 仅回执写入允许触发 CHECK。建过程或 CALL 失败时必须立即停止，不能补发 DROP。
    with pytest.raises(pymysql.err.OperationalError) as rejected:
        cursor.execute(batch[4])
    _check_seed(rejected.value.args[0] == 3819, "mysql", "replay-check")
    _check_seed(routines() == before, "mysql", "replay-procedures")
    cursor.execute(f"SELECT CAST(@{proc}_status AS SIGNED)")
    _check_seed(cursor.fetchone() == (0,), "mysql", "replay-result")
    cursor.execute(f"SELECT committed FROM {other}_status")
    _check_seed(cursor.fetchall() == ((1,),), "mysql", "pending-receipt")


def _seed_bootstrap_sqlite(*, isolation_level: str | None = "") -> sqlite3.Connection:
    """用发布 MySQL 种子构造含内置用户、客户端与文件配置的 SQLite 测试库。"""
    conn = sqlite3.connect(":memory:", isolation_level=isolation_level)
    conn.executescript(
        """
        CREATE TABLE system_users (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL,
            password TEXT NOT NULL,
            status INTEGER NOT NULL,
            must_change_password INTEGER NOT NULL DEFAULT 0,
            avatar TEXT,
            deleted INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE system_oauth2_client (
            id INTEGER PRIMARY KEY,
            client_id TEXT NOT NULL UNIQUE,
            secret TEXT NOT NULL,
            logo TEXT NOT NULL,
            status INTEGER NOT NULL,
            deleted INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE infra_file_config (
            id INTEGER PRIMARY KEY,
            storage INTEGER NOT NULL,
            config TEXT NOT NULL,
            deleted INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    sys_sql = (TestSqlDialectSeeds.SQL_ROOT / "mysql/system/01_system_data.sql").read_text(
        encoding="utf-8"
    )
    mem_sql = (TestSqlDialectSeeds.SQL_ROOT / "mysql/member/01_member_data.sql").read_text(
        encoding="utf-8"
    )
    inf_sql = (TestSqlDialectSeeds.SQL_ROOT / "mysql/infra/01_infra_data.sql").read_text(
        encoding="utf-8"
    )
    for row in _parse_insert_rows(sys_sql, "system_users"):
        conn.execute(
            "INSERT INTO system_users "
            "(id, username, password, status, must_change_password, avatar, deleted) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                row["id"],
                row["username"],
                row["password"],
                row["status"],
                int(bool(row["must_change_password"])),
                row["avatar"],
                int(bool(row["deleted"])),
            ),
        )
    for row in _parse_insert_rows(sys_sql, "system_oauth2_client") + _parse_insert_rows(
        mem_sql, "system_oauth2_client"
    ):
        conn.execute(
            "INSERT INTO system_oauth2_client "
            "(id, client_id, secret, logo, status, deleted) VALUES (?, ?, ?, ?, ?, ?)",
            (
                row["id"],
                row["client_id"],
                row["secret"],
                row["logo"],
                row["status"],
                int(bool(row["deleted"])),
            ),
        )
    for row in _parse_insert_rows(inf_sql, "infra_file_config"):
        conn.execute(
            "INSERT INTO infra_file_config (id, storage, config, deleted) VALUES (?, ?, ?, ?)",
            (row["id"], row["storage"], row["config"], int(bool(row["deleted"]))),
        )
    if isolation_level is not None:
        conn.commit()
    return conn


class TestSqlDialectSeeds:
    ROOT = Path(__file__).resolve().parents[3]
    SQL_ROOT = ROOT / "dushan-backend/sql"
    TOOL = ROOT / "dushan-test/tools/sql-dialects/seed_sql_converter.py"
    DIALECTS = ("mysql", "tidb", "oceanbase", "postgresql", "opengauss", "kingbase", "dm")

    @staticmethod
    @pytest.fixture(scope="class")
    def converter():
        """加载独立 CLI 工具和业务模型。"""
        spec = importlib.util.spec_from_file_location(
            "seed_sql_converter", TestSqlDialectSeeds.TOOL
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for name in TABLE_COUNTS:
            DdlCli._import_models(f"module_{name}")
        return module.SeedSqlConverter

    @staticmethod
    @pytest.mark.parametrize("hash_seed", ["1", "527"])
    def test_generated_seeds_match_committed_files(tmp_path, hash_seed):
        """不同哈希种子的独立进程都必须生成与发布文件逐字节相同的种子。"""
        environment = {
            **os.environ,
            "PYTHONPATH": str(TestSqlDialectSeeds.ROOT / "dushan-backend"),
            "PYTHONHASHSEED": hash_seed,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
        }
        subprocess.run(
            [
                sys.executable,
                "-B",
                str(TestSqlDialectSeeds.TOOL),
                "--sql-root",
                str(TestSqlDialectSeeds.SQL_ROOT),
                "--output-root",
                str(tmp_path),
            ],
            env=environment,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        generated = sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*.sql"))
        committed = sorted(
            path.relative_to(TestSqlDialectSeeds.SQL_ROOT)
            for dialect in TestSqlDialectSeeds.DIALECTS
            if dialect != "mysql"
            for path in (TestSqlDialectSeeds.SQL_ROOT / dialect).rglob("*.sql")
            if not path.name.startswith("00_")
        )
        assert generated == committed
        assert len(generated) == 126
        for relative in generated:
            _check_seed(
                (tmp_path / relative).read_bytes()
                == (TestSqlDialectSeeds.SQL_ROOT / relative).read_bytes(),
                relative.parts[0],
                "seed-bytes",
            )

    @staticmethod
    @pytest.mark.parametrize("dialect", DIALECTS)
    def test_each_database_matches_install_manifest(dialect):
        """每种数据库均包含完整的初始化文件。"""
        directory = TestSqlDialectSeeds.SQL_ROOT / dialect
        assert sorted(
            path.relative_to(directory).as_posix()
            for path in directory.rglob("*")
            if path.is_file()
        ) == sorted(RELEASE_SQL_FILES)

    @staticmethod
    @pytest.mark.parametrize("dialect", DIALECTS)
    def test_all_dialect_sql_files_use_pure_lf(dialect):
        """七种数据库全部建表与种子 SQL 均使用纯 LF，不得包含 CRLF。"""
        directory = TestSqlDialectSeeds.SQL_ROOT / dialect
        for relative in RELEASE_SQL_FILES:
            path = directory / relative
            _check_seed(b"\r\n" not in path.read_bytes(), dialect, "line-endings")

    @staticmethod
    @pytest.mark.parametrize("dialect", ("mysql", "tidb", "oceanbase"))
    @pytest.mark.parametrize("relative", RELEASE_SQL_FILES)
    def test_mysql_family_sql_sets_charset_first(dialect, relative):
        """含非 ASCII 字符的发布脚本必须自行声明连接字符集，不能依赖客户端默认值。"""
        sql = (TestSqlDialectSeeds.SQL_ROOT / dialect / relative).read_text(encoding="utf-8")
        if not sql.isascii():
            lines = map(str.strip, sql.splitlines())
            first = next(line for line in lines if line and not line.startswith("--"))
            _check_seed(first == "SET NAMES utf8mb4;", dialect, "first-statement")

    @staticmethod
    @pytest.mark.parametrize("dialect", DIALECTS)
    @pytest.mark.parametrize("module_name", TABLE_COUNTS)
    def test_offline_ddl_matches_published_files(tmp_path, dialect, module_name):
        """通过真实 CLI 独立导出每种方言，文件头、字符集声明、建表语句和换行均须逐字节一致。"""
        __tracebackhide__ = True
        output = tmp_path / f"00_module_{module_name}.sql"
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "framework.starter_database.ddl",
                "--package",
                f"module_{module_name}",
                "--dialect",
                dialect,
                "--output",
                str(output),
            ],
            env={
                **os.environ,
                "PYTHONPATH": str(TestSqlDialectSeeds.ROOT / "dushan-backend"),
                "PYTHONHASHSEED": "0",
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONIOENCODING": "utf-8",
            },
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        source = (
            TestSqlDialectSeeds.SQL_ROOT / dialect / module_name / f"00_module_{module_name}.sql"
        )
        actual = output.read_bytes()
        _check_seed(actual == source.read_bytes(), dialect, "ddl-bytes")
        _check_seed(
            actual.count(b"CREATE TABLE ") == TABLE_COUNTS[module_name],
            dialect,
            "table-count",
        )

    @staticmethod
    def test_opengauss_offline_identity_uses_serial(converter):
        """openGauss 未连接时也按已确认的 PG 9.2 能力导出自增列。"""
        __tracebackhide__ = True
        exporter = DdlExporter(Base.metadata, "opengauss")
        ddl = exporter._table(Base.metadata.tables["system_users"])
        _check_seed("id BIGSERIAL NOT NULL" in ddl, "opengauss", "serial")
        _check_seed("GENERATED BY DEFAULT AS IDENTITY" not in ddl, "opengauss", "identity")

    @staticmethod
    def test_dm_virtual_unique_indexes_preserve_other_dialects(converter):
        """达梦独立唯一索引不改变模型约束及同进程内其他六库的输出。"""
        __tracebackhide__ = True
        table = Base.metadata.tables["system_post"]
        others = tuple(name for name in TestSqlDialectSeeds.DIALECTS if name != "dm")
        before = {
            name: DdlExporter(Base.metadata, name).export(title="metadata reuse") for name in others
        }
        dm = DdlExporter(Base.metadata, "dm")._table(table)
        _check_seed("CONSTRAINT uq_system_post_" not in dm, "dm", "unique")
        _check_seed(
            (
                "CREATE UNIQUE INDEX uq_system_post_active_0 ON system_post ("
                "code, active_key, CASE WHEN active_key IS NOT NULL THEN NULL ELSE id END)"
            )
            in dm,
            "dm",
            "unique-index",
        )
        DdlExporter(Base.metadata, "dm").export(title="metadata reuse")
        for name in others:
            _check_seed(
                DdlExporter(Base.metadata, name).export(title="metadata reuse") == before[name],
                name,
                "metadata",
            )

    @staticmethod
    @pytest.mark.parametrize("dialect", ["postgresql", "dm"])
    def test_string_boolean_identifier_and_time_conversion(converter, dialect):
        """字符串中的 SQL 片段、分号、引号、通配符和反斜杠必须保持原值。"""
        __tracebackhide__ = True
        source = r"""
            SET NAMES utf8mb4;
            SET time_zone = '+00:00';
            INSERT IGNORE INTO `infra_file_config` (`id`, `name`, `remark`, `master`, `deleted`, `create_time`)
            VALUES (71, 'O\'Reilly', 'NOW(); `id` b\'0\' 100% a_b C:\\dir', 1, b'0', UTC_TIMESTAMP());
        """
        result = converter.convert(source, dialect, "fixture.sql")
        _check_seed("'O''Reilly'" in result, dialect, "quote")
        _check_seed("'NOW(); `id` b''0'' 100% a_b C:\\dir'" in result, dialect, "literal")
        _check_seed(
            "INSERT INTO infra_file_config (id, name, remark, master, deleted, create_time)"
            in result,
            dialect,
            "columns",
        )
        _check_seed("INSERT IGNORE" not in result, dialect, "ignore")
        if dialect == "postgresql":
            _check_seed(
                "TRUE, FALSE, (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')" in result, dialect, "time"
            )
            _check_seed(
                "SET standard_conforming_strings = on;" in result, dialect, "standard-strings"
            )
            _check_seed(
                (
                    "SELECT setval(pg_get_serial_sequence('infra_file_config', 'id'), MAX(id), true) "
                    "FROM infra_file_config;"
                )
                in result,
                dialect,
                "sequence",
            )
        else:
            _check_seed("1, 0, GETUTCDATE()" in result, dialect, "time")
            _check_seed(
                "SET IDENTITY_INSERT infra_file_config ON;" in result, dialect, "identity-on"
            )
            _check_seed(
                "SET IDENTITY_INSERT infra_file_config OFF;" in result, dialect, "identity-off"
            )

    @staticmethod
    @pytest.mark.parametrize(
        "source",
        [
            "DELETE FROM system_post;",
            "SET time_zone = '+08:00';",
            "INSERT INTO system_post (id) SELECT 1;",
            "INSERT INTO system_post (id) VALUES (ABS(1));",
            "INSERT INTO system_post (name) VALUES ('a' 'b');",
            "INSERT INTO system_post (id, deleted) VALUES (1, 7);",
            "INSERT INTO system_post (id) VALUES (1)",
        ],
        ids=[
            "delete",
            "time-zone",
            "insert-select",
            "function",
            "adjacent-strings",
            "invalid-boolean",
            "missing-terminator",
        ],
    )
    def test_unrecognized_seed_syntax_fails_explicitly(converter, source):
        """源种子超出已支持语法时停止生成，禁止默默遗漏数据或语义。"""
        __tracebackhide__ = True
        with pytest.raises(ValueError):
            converter.convert(source, "postgresql", "fixture.sql")

    @staticmethod
    def test_seven_dialects_have_identical_logical_schema_structure():
        """七套方言建表脚本必须逻辑一致，并覆盖模型表数、有效唯一、可空列、排序规则与生成列。"""
        __tracebackhide__ = True
        schemas: dict[str, dict[str, dict]] = {}
        raw_ddls: dict[tuple[str, str], str] = {}

        for dialect in TestSqlDialectSeeds.DIALECTS:
            dialect_schema: dict[str, dict] = {}
            for module_name, expected_table_count in TABLE_COUNTS.items():
                sql_path = (
                    TestSqlDialectSeeds.SQL_ROOT
                    / dialect
                    / module_name
                    / f"00_module_{module_name}.sql"
                )
                sql_text = sql_path.read_text(encoding="utf-8")
                raw_ddls[(dialect, module_name)] = sql_text
                parsed = _parse_logical_ddl(sql_text, dialect)
                assert len(parsed) == expected_table_count, (dialect, module_name, len(parsed))
                if module_name == "pay":
                    assert sum(len(table["indexes"]) for table in parsed.values()) == 13
                    assert sum(len(table["uniques"]) for table in parsed.values()) == 14
                    assert sum(len(table["foreign_keys"]) for table in parsed.values()) == 11
                if module_name == "ai":
                    assert sum(len(table["indexes"]) for table in parsed.values()) == 5
                    assert sum(len(table["uniques"]) for table in parsed.values()) == 7
                    assert sum(len(table["foreign_keys"]) for table in parsed.values()) == 7
                    assert sum(len(table["checks"]) for table in parsed.values()) == 21
                if module_name == "trade":
                    assert all(table["primary_key"] == ("id",) for table in parsed.values())
                    assert sum(len(table["indexes"]) for table in parsed.values()) == 5
                    assert sum(len(table["uniques"]) for table in parsed.values()) == 7
                    assert sum(len(table["foreign_keys"]) for table in parsed.values()) == 2
                    assert sum(len(table["checks"]) for table in parsed.values()) == 23
                if module_name == "product":
                    assert all(table["primary_key"] == ("id",) for table in parsed.values())
                    assert sum(len(table["indexes"]) for table in parsed.values()) == 6
                    assert sum(len(table["uniques"]) for table in parsed.values()) == 8
                    assert not any(table["foreign_keys"] for table in parsed.values())
                    assert sum(len(table["checks"]) for table in parsed.values()) == 26
                dialect_schema.update(parsed)
            assert len(dialect_schema) == 109, (dialect, len(dialect_schema))
            schemas[dialect] = dialect_schema

        baseline = schemas["mysql"]
        for dialect in TestSqlDialectSeeds.DIALECTS[1:]:
            other = schemas[dialect]
            assert set(other) == set(baseline), (dialect, set(other) ^ set(baseline))
            for table_name in sorted(baseline):
                left = baseline[table_name]
                right = other[table_name]
                assert left["primary_key"] == right["primary_key"], (
                    dialect,
                    table_name,
                )
                assert left["foreign_keys"] == right["foreign_keys"], (dialect, table_name)
                assert left["checks"] == right["checks"], (dialect, table_name)
                assert left["uniques"] == right["uniques"], (dialect, table_name)
                assert left["indexes"] == right["indexes"], (dialect, table_name)
                assert len(left["columns"]) == len(right["columns"]), (dialect, table_name)
                for col_left, col_right in zip(left["columns"], right["columns"]):
                    l_name, l_type, l_nn, l_gen, l_id, l_def = col_left
                    r_name, r_type, r_nn, r_gen, r_id, r_def = col_right
                    if (dialect, table_name, l_name) == ("dm", "trade_refund", "live_key"):
                        # DM8 不允许索引包含 IN 的虚拟列，逐项对照两种表达式的真值。
                        assert " IN " not in r_gen
                        with closing(sqlite3.connect(":memory:")) as db:
                            for state in ("REQUESTED", "APPROVED", "SUCCESS", "REJECTED"):
                                for deleted in (0, 1):
                                    live = state != "REJECTED" and deleted == 0
                                    expected = 1 if live else None
                                    assert db.execute(
                                        f"SELECT {l_gen}, {r_gen} FROM (SELECT ? AS state, ? AS deleted)",
                                        (state, deleted),
                                    ).fetchone() == (expected, expected)
                    else:
                        assert l_gen == r_gen, (dialect, table_name, l_name)
                    assert (l_name, l_nn, l_id) == (r_name, r_nn, r_id), (
                        dialect,
                        table_name,
                        col_left,
                        col_right,
                    )
                    if dialect == "dm" and r_type == "SMALLINT_OR_BOOL":
                        assert l_type in ("SMALLINT", "BOOL"), (table_name, col_left, col_right)
                    else:
                        assert l_type == r_type, (dialect, table_name, col_left, col_right)
                    if (
                        dialect == "oceanbase"
                        and table_name == "system_social_client"
                        and l_name == "auth_config"
                    ):
                        assert r_def is None
                    else:
                        assert l_def == r_def, (dialect, table_name, col_left, col_right)

        # 核心表结构与约束契约核验
        users_cols = {col[0]: col for col in baseline["system_users"]["columns"]}
        for nullable_col in ("email", "mobile", "avatar"):
            _, _, not_null, _, _, default_val = users_cols[nullable_col]
            assert not_null is False, nullable_col
            assert default_val is None, nullable_col
        assert baseline["system_users"]["uniques"] == {
            ("uq_system_users_active_0", ("username", "active_key"))
        }

        approve = baseline["system_oauth2_approve"]
        approve_cols = {col[0]: col for col in approve["columns"]}
        assert approve_cols["client_record_id"][:3] == ("client_record_id", "BIGINT", True)
        assert (
            "fk_system_oauth2_approve_client_record_id",
            ("client_record_id",),
            "system_oauth2_client",
            ("id",),
        ) in approve["foreign_keys"]
        assert (
            "ix_system_oauth2_approve_subject_client",
            ("user_id", "user_type", "client_record_id"),
        ) in approve["indexes"]

        code_cols = {col[0]: col for col in baseline["system_oauth2_code"]["columns"]}
        assert code_cols["code_challenge"][:3] == ("code_challenge", "VARCHAR(128)", False)
        assert code_cols["code_challenge_method"][:3] == (
            "code_challenge_method",
            "VARCHAR(16)",
            False,
        )

        sms_cols = {col[0] for col in baseline["system_sms_code"]["columns"]}
        assert "code" not in sms_cols
        assert {
            "code_digest",
            "code_salt",
            "user_type",
            "user_id",
            "credential_revision",
            "expires_time",
            "is_debug",
            "invalidated",
        } <= sms_cols

        for mysql_like in ("mysql", "tidb", "oceanbase"):
            infra_sql = raw_ddls[(mysql_like, "infra")]
            _check_seed(
                "storage_path VARCHAR(1000) COLLATE utf8mb4_bin NOT NULL" in infra_sql,
                mysql_like,
                "storage-path",
            )
            _check_seed(
                "url VARCHAR(255) COLLATE utf8mb4_bin NOT NULL" in infra_sql, mysql_like, "url"
            )
            _check_seed(
                "path VARCHAR(255) COLLATE utf8mb4_bin NOT NULL" in infra_sql,
                mysql_like,
                "file-path",
            )

        for log_table in ("infra_api_access_log", "infra_api_error_log"):
            log_cols = {col[0]: col for col in baseline[log_table]["columns"]}
            assert log_cols["user_id"][1] == "BIGINT"
            assert log_cols["user_type"][1] == "SMALLINT"

        address = baseline["member_address"]
        address_cols = {col[0]: col for col in address["columns"]}
        assert address_cols["default_active_key"][3] == (
            "CASE WHEN (deleted = 0 AND default_status = 1) THEN 1 ELSE NULL END"
        )
        assert ("uq_member_address_default", ("user_id", "default_active_key")) in address[
            "uniques"
        ]

        exp_rec = baseline["member_experience_record"]
        exp_cols = {col[0]: col for col in exp_rec["columns"]}
        assert exp_cols["active_key"][3] == "CASE WHEN (deleted = 0) THEN 1 ELSE NULL END"
        assert (
            "uq_member_exp_rec_biz",
            ("user_id", "biz_type", "biz_id", "active_key"),
        ) in exp_rec["uniques"]

        point_rec = baseline["member_point_record"]
        point_cols = {col[0]: col for col in point_rec["columns"]}
        assert point_cols["frozen_point"][:3] == ("frozen_point", "INTEGER", True)
        assert point_cols["balance_op_active_key"][3] == (
            "CASE WHEN (deleted = 0 AND action BETWEEN 1 AND 2) THEN 1 ELSE NULL END"
        )
        assert point_cols["admin_biz_active_key"][3] == (
            "CASE WHEN (deleted = 0 AND biz_type = 2) THEN 1 ELSE NULL END"
        )
        assert (
            "uq_member_point_rec_balance_op",
            ("user_id", "biz_type", "biz_id", "balance_op_active_key"),
        ) in point_rec["uniques"]
        assert (
            "uq_member_point_rec_admin_biz",
            ("biz_id", "admin_biz_active_key"),
        ) in point_rec["uniques"]
        assert (
            "ix_member_point_rec_frozen",
            ("user_id", "action", "frozen_point"),
        ) in point_rec["indexes"]

    @staticmethod
    @pytest.mark.parametrize("dialect", DIALECTS)
    def test_trade_seeds_match_contracts(dialect):
        """逐库核对交易合同，支付模块单独安装停用的模拟付款按钮。"""
        contracts = TestSqlDialectSeeds.ROOT / "dushan-test/module_trade/contracts"
        jobs = json.loads((contracts / "jobs.json").read_text(encoding="utf-8"))
        menus = json.loads((contracts / "menus.json").read_text(encoding="utf-8"))
        root = TestSqlDialectSeeds.SQL_ROOT / dialect
        trade = (root / "trade/01_trade_data.sql").read_text(encoding="utf-8")
        pay = (root / "pay/03_system_menu_data_pay.sql").read_text(encoding="utf-8")
        rows = _parse_insert_rows(trade, "system_menu")
        assert len(rows) == 12
        rows.extend(
            row
            for row in _parse_insert_rows(pay, "system_menu")
            if row["permission"] == "pay:order:mock-pay"
        )
        assert [
            dict(
                id=str(row["id"]),
                parentId=str(row["parent_id"]),
                name=row["name"],
                kind=row["kind"],
                sort=row["sort"],
                path=row["path"],
                component=row["component"],
                componentName=row["component_name"],
                permission=row["permission"],
                status=row["status"],
                dataPermission=row["data_permission"],
            )
            for row in rows
        ] == menus
        assert not _parse_insert_rows(trade, "system_role_menu")
        assert not _parse_insert_rows(trade, "pay_channel")
        (app,) = _parse_insert_rows(trade, "pay_app")
        assert (
            dict(
                id=str(app["id"]),
                appCode=app["app_code"],
                name=app["name"],
                status=app["status"],
                version=app["version"],
            )
            == jobs["payApp"]
        )
        (group,) = _parse_insert_rows(trade, "infra_config_type")
        cfg = jobs["config"]
        assert (str(group["id"]), group["code"], group["module"], group["status"]) == (
            cfg["typeId"],
            cfg["typeCode"],
            cfg["module"],
            1,
        )
        for row, param in zip(
            _parse_insert_rows(trade, "infra_config_data"), cfg["params"], strict=True
        ):
            assert (str(row["id"]), row["type_id"], row["key"], row["value"]) == (
                param["id"],
                group["id"],
                param["key"],
                str(param["initial"]),
            )
            assert json.loads(row["input_props"]) == {
                "min": param["min"],
                "max": param["max"],
                "step": 1,
                "precision": 0,
            }
        for row, job in zip(_parse_insert_rows(trade, "infra_job"), jobs["jobs"], strict=True):
            assert (
                str(row["id"]),
                row["name"],
                row["handler_name"],
                row["cron_expression"],
            ) == (job["id"], job["name"], job["key"], job["cron"])
            assert json.loads(row["handler_param"]) == jobs["seed"]["handlerParam"]
            assert json.loads(row["parameters"]) == jobs["seed"]["parameters"]
            for key in (
                "status",
                "retryCount",
                "retryInterval",
                "monitorTimeout",
                "revision",
                "maxInstances",
                "timeoutSeconds",
                "retryBackoff",
                "stopAfterFailure",
            ):
                column = re.sub("[A-Z]", lambda m: "_" + m[0].lower(), key)
                assert row[column] == jobs["seed"][key]

    @staticmethod
    @pytest.mark.parametrize("dialect", DIALECTS)
    def test_ai_seeds_are_disabled_and_unconfigured(dialect):
        """安装只登记运行参数、字典和菜单，不授予接口或角色权限。"""
        root = TestSqlDialectSeeds.SQL_ROOT / dialect / "ai"
        data = (root / "01_ai_data.sql").read_text(encoding="utf-8")
        (policy,) = _parse_insert_rows(data, "ai_tool_policy")
        assert (policy["scope_code"], policy["version"], policy["grants_json"]) == (
            "admin",
            1,
            "[]",
        )
        (group,) = _parse_insert_rows(data, "infra_config_type")
        assert (group["id"], group["code"]) == (10900000020001, "ai_runtime")
        rows = _parse_insert_rows(data, "infra_config_data")
        params = {row["key"]: row["value"] for row in rows}
        assert len(rows) == len(params) == 12
        assert all(row["type_id"] == group["id"] and not row["visible"] for row in rows)
        assert params["ai.enabled"] == "true"
        assert params["ai.mode"] == "read_only"
        dictionaries = (root / "02_system_dict_data_ai.sql").read_text(encoding="utf-8")
        types = {row["type"] for row in _parse_insert_rows(dictionaries, "system_dict_type")}
        values = _parse_insert_rows(dictionaries, "system_dict_data")
        assert len(types) == 6 and len(values) == 26
        assert {row["dict_type"] for row in values} == types
        menus = (root / "03_system_menu_data_ai.sql").read_text(encoding="utf-8")
        for table in ("ai_provider", "ai_model", "system_role_menu"):
            assert not _parse_insert_rows(data + dictionaries + menus, table)

    @staticmethod
    @pytest.mark.parametrize("dialect", DIALECTS)
    def test_non_super_admin_seed_grants_are_delegatable(dialect):
        """非超级管理员的预置授权必须能在菜单权限表单中完整回填。"""
        root = TestSqlDialectSeeds.SQL_ROOT / dialect
        system = (root / "system/01_system_data.sql").read_text(encoding="utf-8")
        roles = {row["id"]: row["code"] for row in _parse_insert_rows(system, "system_role")}
        menus = {
            row["id"]: MenuDO(**row)
            for path in RELEASE_SQL_FILES
            if not Path(path).name.startswith("00_")
            for row in _parse_insert_rows((root / path).read_text(encoding="utf-8"), "system_menu")
        }
        assert len(menus) == 356
        ai = [m for mid, m in menus.items() if 10000000900001 <= mid <= 10000000900402]
        assert len(ai) == 19
        assert len({m.permission for m in ai if m.permission}) == 14
        assert {m.component for m in ai if m.kind == "page"} == {
            "ai/catalog/index",
            "ai/tool/index",
            "ai/chat/index",
            "ai/usage/index",
        }
        bpm = [m for mid, m in menus.items() if 10000000700001 <= mid <= 10000000700504]
        assert len(bpm) == 15
        assert len({m.permission for m in bpm if m.permission}) == 9
        product = [m for mid, m in menus.items() if 10000000600001 <= mid <= 10000000600406]
        assert len(product) == 22
        assert len({m.permission for m in product if m.permission}) == 17
        assert {m.component_name for m in product if m.kind == "page"} == {
            "ProductCategory",
            "ProductBrand",
            "ProductProperty",
            "ProductSpu",
        }
        grants = _parse_insert_rows(system, "system_role_menu")
        assert grants
        assert not any(10000000800001 <= row["menu_id"] <= 10000000800203 for row in grants)
        assert not any(10000000900001 <= row["menu_id"] <= 10000000900402 for row in grants)
        policy = SystemAccessPolicyServiceImpl()
        for grant in grants:
            code = roles[grant["role_id"]]
            if not RoleCodeEnum.is_super_admin(code):
                menu = menus[grant["menu_id"]]
                assert policy.is_delegatable_menu(menu), (dialect, code, menu.id)

    @staticmethod
    @pytest.mark.parametrize("dialect", DIALECTS)
    def test_all_seven_dialects_disable_seed_principals_and_remove_shared_credentials(dialect):
        """七套方言种子均禁用示例账号与内置客户端，移除公开固定凭据，并保留有效用户类型字典。"""
        __tracebackhide__ = True
        prepare = _load_docker_prepare()
        sentinel = prepare.UNINITIALIZED_SENTINEL

        system_seed = (
            TestSqlDialectSeeds.SQL_ROOT / dialect / "system" / "01_system_data.sql"
        ).read_text(encoding="utf-8")
        dict_seed = (
            TestSqlDialectSeeds.SQL_ROOT / dialect / "system" / "02_system_dict_data.sql"
        ).read_text(encoding="utf-8")
        menu_seed = (
            TestSqlDialectSeeds.SQL_ROOT / dialect / "system" / "03_system_menu_data_system.sql"
        ).read_text(encoding="utf-8")
        member_seed = (
            TestSqlDialectSeeds.SQL_ROOT / dialect / "member" / "01_member_data.sql"
        ).read_text(encoding="utf-8")

        forbidden_literals = (
            "admin123",
            "demo123456",
            "dushan-default-secret",
            "dushan-member-secret",
            "$2b$12$sbsUEwky022MhfFxADSpCexYXPL9bp8Gn.Kk/0zVnQTnm4pq9l8ce",
            "$2b$12$Uctklxw9DE6/qcfd2kp4x.CuEUssMoofLKxy5xH5pAld/9BBwQ6ky",
        )
        for text in (system_seed, dict_seed, menu_seed, member_seed):
            for literal in forbidden_literals:
                _check_seed(literal not in text, dialect, "forbidden-literal")

        user_rows = _parse_insert_rows(system_seed, "system_users")
        assert [row["username"] for row in user_rows] == ["admin", "dushan", "jingli", "demo"]
        emails: list[str] = []
        mobiles: list[str] = []
        for row in user_rows:
            assert row["status"] == 0, (dialect, row["username"])
            _check_seed(row["password"] == sentinel, dialect, "password-sentinel")
            _check_seed(
                not PasswordEncoder.is_valid_hash(row["password"]), dialect, "password-hash"
            )
            assert row["must_change_password"] in (True, 1), (dialect, row["username"])
            assert row["avatar"] is None, (dialect, row["username"])
            assert row["username"] == row["username"].lower()
            if row["email"] is not None:
                emails.append(row["email"].lower())
            if row["mobile"] is not None:
                mobiles.append(row["mobile"])
        assert len(emails) == len(set(emails))
        assert len(mobiles) == len(set(mobiles))

        client_rows = _parse_insert_rows(system_seed, "system_oauth2_client") + _parse_insert_rows(
            member_seed, "system_oauth2_client"
        )
        clients_by_id = {row["client_id"]: row for row in client_rows}
        assert set(clients_by_id) == {"default", "member"}
        for client_id, row in clients_by_id.items():
            assert row["status"] == 0, (dialect, client_id)
            _check_seed(row["secret"] == sentinel, dialect, "secret-sentinel")
            assert row["logo"] == "https://localhost/favicon.ico", (dialect, client_id)

        dict_rows = [
            row
            for row in _parse_insert_rows(dict_seed, "system_dict_data")
            if row["dict_type"] == "user_type"
        ]
        assert {(row["value"], row["label"]) for row in dict_rows} == {
            ("1", "会员"),
            ("2", "管理员"),
            ("3", "客户端"),
        }

    @staticmethod
    @pytest.mark.parametrize("dialect", DIALECTS)
    def test_builtin_oauth2_client_seeds_pass_update_validation_roundtrip_and_ttl_change(dialect):
        """七套方言内置客户端种子不填密钥原值提交、缩短有效期与恢复均与写入校验一致。"""
        __tracebackhide__ = True
        system_seed = (
            TestSqlDialectSeeds.SQL_ROOT / dialect / "system" / "01_system_data.sql"
        ).read_text(encoding="utf-8")
        member_seed = (
            TestSqlDialectSeeds.SQL_ROOT / dialect / "member" / "01_member_data.sql"
        ).read_text(encoding="utf-8")
        client_rows = _parse_insert_rows(system_seed, "system_oauth2_client") + _parse_insert_rows(
            member_seed, "system_oauth2_client"
        )
        assert {row["client_id"] for row in client_rows} == {"default", "member"}

        app = FastAPI()
        GlobalExceptionHandler().register(app)
        app.include_router(oauth2_client_controller)
        from module_system.controller.admin.oauth2.vo.client.oauth2_client_update_req_vo import (
            OAuth2ClientUpdateReqVO,
        )

        recorded: list[OAuth2ClientUpdateReqVO] = []

        async def _capture(req_vo: OAuth2ClientUpdateReqVO) -> None:
            recorded.append(req_vo)

        client_service = SimpleNamespace(update_oauth2_client=AsyncMock(side_effect=_capture))
        params = inspect.signature(Oauth2ClientController.update_oauth2_client).parameters
        app.dependency_overrides[params["oauth2_client_service"].default.dependency] = lambda: (
            client_service
        )

        async def _run_http_checks() -> None:
            __tracebackhide__ = True
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as hc:
                for row in client_rows:
                    payload = {
                        "id": str(row["id"]),
                        "clientId": row["client_id"],
                        "name": row["name"],
                        "logo": row["logo"],
                        "description": row["description"],
                        "status": row["status"],
                        "userType": row["user_type"],
                        "accessTokenValiditySeconds": row["access_token_validity_seconds"],
                        "refreshTokenValiditySeconds": row["refresh_token_validity_seconds"],
                        "redirectUris": json.loads(row["redirect_uris"]),
                        "authorizedGrantTypes": json.loads(row["authorized_grant_types"]),
                        "scopes": json.loads(row["scopes"]),
                        "autoApproveScopes": json.loads(row["auto_approve_scopes"]),
                        "authorities": json.loads(row["authorities"]),
                        "resourceIds": json.loads(row["resource_ids"]),
                        "additionalInformation": row["additional_information"],
                    }
                    # 创建和更新均拒绝空图标，只有更新需要读取版本。
                    with pytest.raises(ValidationError):
                        OAuth2ClientSaveReqVO.model_validate({**payload, "logo": ""})
                    payload["credentialRevision"] = row["credential_revision"]
                    with pytest.raises(ValidationError):
                        OAuth2ClientUpdateReqVO.model_validate({**payload, "logo": ""})
                    bad_resp = await hc.put("/oauth2/client/update", json={**payload, "logo": ""})
                    bad_body = bad_resp.json()
                    _check_seed(
                        bad_body["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code,
                        dialect,
                        "invalid-update",
                    )
                    _check_seed(
                        [item["field"] for item in bad_body["error"]["fields"]] == ["logo"],
                        dialect,
                        "invalid-field",
                    )

                    # 原值提交（省略 secret）
                    ok_original = await hc.put("/oauth2/client/update", json=payload)
                    _check_seed(ok_original.json()["code"] == 0, dialect, "update-original")
                    assert recorded[-1].credential_revision == row["credential_revision"]
                    _check_seed(recorded[-1].secret is None, dialect, "update-secret")
                    assert recorded[-1].logo == "https://localhost/favicon.ico"
                    assert recorded[-1].access_token_validity_seconds == 1800

                    # 缩短访问令牌有效期至 20 秒
                    ok_short = await hc.put(
                        "/oauth2/client/update",
                        json={**payload, "accessTokenValiditySeconds": 20},
                    )
                    _check_seed(ok_short.json()["code"] == 0, dialect, "shorten-ttl")
                    assert recorded[-1].access_token_validity_seconds == 20

                    # 恢复访问令牌有效期为 1800 秒
                    ok_restored = await hc.put(
                        "/oauth2/client/update",
                        json={**payload, "accessTokenValiditySeconds": 1800},
                    )
                    _check_seed(ok_restored.json()["code"] == 0, dialect, "restore-ttl")
                    assert recorded[-1].access_token_validity_seconds == 1800

        asyncio.run(_run_http_checks())
        assert len(recorded) == 6

    @staticmethod
    def test_prepare_generates_unique_seven_dialect_bootstrap_and_enforces_one_time_init(
        tmp_path, monkeypatch, capsys
    ):
        """独立初始化每次生成唯一凭据与七库脚本，不回显密钥，且严格只允许在空库执行一次。"""
        __tracebackhide__ = True
        prepare = _load_docker_prepare()
        monkeypatch.chdir(tmp_path)

        origin_one = "https://admin.example.com:18443"
        origin_two = "https://portal.example.org"
        run_one = tmp_path / "Temp" / "run-one"
        run_two = tmp_path / "Temp" / "run-two"

        def generate(output, origin):
            __tracebackhide__ = True
            try:
                _prepare_seed(prepare, output, origin)
            finally:
                captured = capsys.readouterr()
            return captured.out + captured.err

        out_one = generate(run_one, origin_one)
        out_two = generate(run_two, origin_two)

        creds_one = json.loads((run_one / "credentials.json").read_text(encoding="utf-8"))
        creds_two = json.loads((run_two / "credentials.json").read_text(encoding="utf-8"))

        for key in ("admin", "oauth2-default-secret", "oauth2-member-secret", "mysql-password"):
            _check_seed(creds_one[key] != creds_two[key], "mysql", "unique-credential")

        for credentials in (creds_one, creds_two):
            for key, value in credentials.items():
                if key not in {"admin_username", "origin"}:
                    _check_seed(
                        value not in out_one and value not in out_two, "mysql", "credential-output"
                    )
            for key in ("oauth2-default-secret", "oauth2-member-secret"):
                secret = credentials[key]
                _check_seed(len(secret) >= 32, "mysql", "secret-length")
                _check_seed(secret != prepare.UNINITIALIZED_SENTINEL, "mysql", "secret-sentinel")
                _check_seed(
                    secret not in {"dushan-default-secret", "dushan-member-secret"},
                    "mysql",
                    "shared-secret",
                )

        for output in (out_one, out_two):
            _check_seed(
                not re.search(
                    r"\b(?:CREATE (?:TEMPORARY TABLE|PROCEDURE)|CALL|DROP (?:TEMPORARY TABLE|PROCEDURE)|INSERT INTO|UPDATE)\s",
                    output,
                    re.I,
                ),
                "mysql",
                "script-output",
            )

        # 重复准备既有目录必须失败
        with _private_sql_output(), pytest.raises(FileExistsError):
            prepare.prepare(run_one, origin_one)

        # 非法或超长站点源直接拒绝且不创建目录
        for bad_origin in (
            "https://bad'quote.example.com",
            "https://a" + "b" * 240 + ".example.com",
        ):
            bad_dir = tmp_path / "Temp" / ("bad-" + uuid4().hex[:8])
            with _private_sql_output(), pytest.raises(ValueError):
                prepare.prepare(bad_dir, bad_origin)
            assert not bad_dir.exists()

        # bootstrap-sql/ 仅保留 MySQL 存储过程脚本且与 mysql-init/ 一致，其余六种方言不生成裸激活脚本
        mysql_entry = (run_one / "mysql-init" / "999_deployment_credentials.sql").read_bytes()
        _check_seed(b"\r\n" not in mysql_entry, "mysql", "entry-lf")
        generated_bootstrap_files = sorted(
            path.name for path in (run_one / "bootstrap-sql").glob("*.sql")
        )
        assert generated_bootstrap_files == ["mysql_999_deployment_credentials.sql"]
        script_path = run_one / "bootstrap-sql" / "mysql_999_deployment_credentials.sql"
        raw_bytes = script_path.read_bytes()
        _check_seed(b"\r\n" not in raw_bytes, "mysql", "script-lf")
        _check_seed(raw_bytes == mysql_entry, "mysql", "script-bytes")
        script_text = raw_bytes.decode("utf-8")
        proc, _ = _mysql_bootstrap_batch(script_text)
        other_script = (run_two / "bootstrap-sql" / script_path.name).read_text(encoding="utf-8")
        other_proc, _ = _mysql_bootstrap_batch(other_script)
        _check_seed(proc != other_proc, "mysql", "batch-identity")
        for fragment in (
            f"logo='{origin_one}/favicon.ico'",
            f'{{"domain":"{origin_one}"}}',
            creds_one["oauth2-default-secret"],
            creds_one["oauth2-member-secret"],
            prepare.UNINITIALIZED_SENTINEL,
            "must_change_password=1",
            "deleted=0",
            "START TRANSACTION;",
            "ROW_COUNT()",
            "SIGNAL SQLSTATE '45000'",
        ):
            _check_seed(fragment in script_text, "mysql", "bootstrap-script")

        for dialect in TestSqlDialectSeeds.DIALECTS:
            stmts = prepare.bootstrap_statements(
                dialect,
                admin_password_hash=bcrypt.hashpw(
                    creds_one["admin"].encode(), bcrypt.gensalt(rounds=12)
                ).decode(),
                default_client_secret=creds_one["oauth2-default-secret"],
                member_client_secret=creds_one["oauth2-member-secret"],
                origin=origin_one,
            )
            joined = "\n".join(stmts)
            if dialect in {"postgresql", "opengauss", "kingbase"}:
                _check_seed("must_change_password=TRUE" in joined, dialect, "change-password")
                _check_seed("deleted=FALSE" in joined, dialect, "deleted")
            else:
                _check_seed("must_change_password=1" in joined, dialect, "change-password")
                _check_seed("deleted=0" in joined, dialect, "deleted")
            if dialect != "mysql":
                with pytest.raises(ValueError, match="mysql"):
                    prepare.render_bootstrap_sql(
                        dialect,
                        admin_password_hash=bcrypt.hashpw(
                            creds_one["admin"].encode(), bcrypt.gensalt(rounds=12)
                        ).decode(),
                        default_client_secret=creds_one["oauth2-default-secret"],
                        member_client_secret=creds_one["oauth2-member-secret"],
                        origin=origin_one,
                    )

        # 真实 SQLite 数据库端到端验证：从发布种子装载 -> 首次激活 -> 二次拒绝与重放零写入
        hash_one = bcrypt.hashpw(creds_one["admin"].encode(), bcrypt.gensalt(rounds=12)).decode()
        hash_two = bcrypt.hashpw(creds_two["admin"].encode(), bcrypt.gensalt(rounds=12)).decode()

        conn = _seed_bootstrap_sqlite()
        try:
            # 首次初始化成功
            _activate_seed(
                prepare,
                conn,
                dialect="mysql",
                admin_password_hash=hash_one,
                default_client_secret=creds_one["oauth2-default-secret"],
                member_client_secret=creds_one["oauth2-member-secret"],
                origin=origin_one,
            )
            users = {
                row[0]: row[1:]
                for row in conn.execute(
                    "SELECT username, password, status, must_change_password FROM system_users"
                ).fetchall()
            }
            _check_seed(users["admin"][1:] == (1, 1), "mysql", "admin-status")
            _check_seed(PasswordEncoder.is_valid_hash(users["admin"][0]), "mysql", "admin-hash")
            _check_seed(
                bcrypt.checkpw(creds_one["admin"].encode(), users["admin"][0].encode()),
                "mysql",
                "admin-password",
            )
            for example_name in ("dushan", "jingli", "demo"):
                _check_seed(
                    users[example_name] == (prepare.UNINITIALIZED_SENTINEL, 0, 1),
                    "mysql",
                    "disabled-user",
                )

            clients = {
                row[0]: row[1:]
                for row in conn.execute(
                    "SELECT client_id, secret, logo, status FROM system_oauth2_client"
                ).fetchall()
            }
            _check_seed(
                clients["default"]
                == (
                    creds_one["oauth2-default-secret"],
                    f"{origin_one}/favicon.ico",
                    1,
                ),
                "mysql",
                "default-client",
            )
            _check_seed(
                clients["member"]
                == (
                    creds_one["oauth2-member-secret"],
                    f"{origin_one}/favicon.ico",
                    1,
                ),
                "mysql",
                "member-client",
            )
            file_cfg = conn.execute(
                "SELECT config FROM infra_file_config WHERE id=10300000040001"
            ).fetchone()[0]
            _check_seed(json.loads(file_cfg) == {"domain": origin_one}, "mysql", "file-config")

            # 模拟上线后部署者新增用户、管理员完成首次改密并轮换密钥
            rotated_admin_hash = bcrypt.hashpw(
                b"Rotated#Pass2026", bcrypt.gensalt(rounds=12)
            ).decode()
            rotated_default_secret = prepare.generate_client_secret()
            conn.execute(
                "UPDATE system_users SET password=?, must_change_password=0 WHERE id=10100000010001",
                (rotated_admin_hash,),
            )
            conn.execute(
                "INSERT INTO system_users "
                "(id, username, password, status, must_change_password, avatar, deleted) "
                "VALUES (10100000019999, 'opsadmin', ?, 1, 0, NULL, 0)",
                (rotated_admin_hash,),
            )
            conn.execute(
                "UPDATE system_oauth2_client SET secret=? WHERE client_id='default'",
                (rotated_default_secret,),
            )
            conn.execute(
                "UPDATE infra_file_config SET config=? WHERE id=10300000040001",
                (json.dumps({"domain": "https://cdn.example.com"}, separators=(",", ":")),),
            )
            conn.commit()
            snapshot_before_replay = (
                conn.execute("SELECT * FROM system_users ORDER BY id").fetchall(),
                conn.execute("SELECT * FROM system_oauth2_client ORDER BY id").fetchall(),
                conn.execute("SELECT * FROM infra_file_config ORDER BY id").fetchall(),
            )

            # 第二次调用 apply_bootstrap 必须立即报受控状态冲突错误且零写入
            with pytest.raises(RuntimeError) as second_exc:
                prepare.apply_bootstrap(
                    conn,
                    dialect="mysql",
                    admin_password_hash=hash_two,
                    default_client_secret=creds_two["oauth2-default-secret"],
                    member_client_secret=creds_two["oauth2-member-secret"],
                    origin=origin_two,
                )
            _check_seed(
                "BOOTSTRAP_STATE_CONFLICT" in str(second_exc.value), "mysql", "replay-conflict"
            )
            # 即使单独执行四条 UPDATE，对已激活库也必须全部零行影响
            for stmt in prepare.bootstrap_statements(
                "mysql",
                admin_password_hash=hash_two,
                default_client_secret=creds_two["oauth2-default-secret"],
                member_client_secret=creds_two["oauth2-member-secret"],
                origin=origin_two,
            ):
                cur = conn.execute(stmt)
                assert cur.rowcount == 0
            conn.commit()
            snapshot_after_replay = (
                conn.execute("SELECT * FROM system_users ORDER BY id").fetchall(),
                conn.execute("SELECT * FROM system_oauth2_client ORDER BY id").fetchall(),
                conn.execute("SELECT * FROM infra_file_config ORDER BY id").fetchall(),
            )
            _check_seed(snapshot_after_replay == snapshot_before_replay, "mysql", "replay-snapshot")
        finally:
            conn.close()

        # 反例：若库中仅部分主体已被激活，apply_bootstrap 必须在前置检查即失败且零写入
        partial_conn = _seed_bootstrap_sqlite()
        try:
            partial_conn.execute(
                "UPDATE system_oauth2_client SET secret=?, status=1 WHERE client_id='default'",
                (prepare.generate_client_secret(),),
            )
            partial_conn.commit()
            partial_before = (
                partial_conn.execute("SELECT * FROM system_users ORDER BY id").fetchall(),
                partial_conn.execute("SELECT * FROM system_oauth2_client ORDER BY id").fetchall(),
                partial_conn.execute("SELECT * FROM infra_file_config ORDER BY id").fetchall(),
            )
            with pytest.raises(RuntimeError):
                prepare.apply_bootstrap(
                    partial_conn,
                    dialect="mysql",
                    admin_password_hash=hash_one,
                    default_client_secret=creds_one["oauth2-default-secret"],
                    member_client_secret=creds_one["oauth2-member-secret"],
                    origin=origin_one,
                )
            partial_after = (
                partial_conn.execute("SELECT * FROM system_users ORDER BY id").fetchall(),
                partial_conn.execute("SELECT * FROM system_oauth2_client ORDER BY id").fetchall(),
                partial_conn.execute("SELECT * FROM infra_file_config ORDER BY id").fetchall(),
            )
            _check_seed(partial_after == partial_before, "mysql", "partial-snapshot")
        finally:
            partial_conn.close()

    @staticmethod
    def test_real_mysql_empty_load_bootstrap_once_and_builtin_client_roundtrip(tmp_path):
        """真 MySQL 空库装载 30 份 SQL，核对 109 表、约束与排序规则、示例不可用、一次性初始化与内置客户端往返更新。"""
        if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
            pytest.skip("需要本轮独立 MySQL/Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")

        __tracebackhide__ = True
        prep_mod = _load_docker_prepare_module()
        prepare = prep_mod.Prepare
        root = TestSqlDialectSeeds.ROOT
        sql_files = [
            TestSqlDialectSeeds.SQL_ROOT / "mysql" / relative for relative in RELEASE_SQL_FILES
        ]
        assert len(sql_files) == 30

        with owned_mysql_database(
            resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
            default_prefix="dialect_init_",
            purpose="seven_dialect_mysql_bootstrap",
            repo_root=root,
            sql_files=sql_files,
            include_redis_db=0,
        ) as (resources, db_name, connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT table_name, table_type FROM information_schema.tables "
                    "WHERE table_schema=%s ORDER BY table_name",
                    (db_name,),
                )
                rows = cursor.fetchall()
                marker_types = [kind for name, kind in rows if name == "dushan_test_owner"]
                assert marker_types == ["BASE TABLE"]
                verify_live_mysql(connection, resources, owned_name=db_name, work_connection=True)
                tables = [name for name, _ in rows]
                tables.remove("dushan_test_owner")
                assert len(tables) == 109
                assert sum(name.startswith("system_") for name in tables) == 33
                assert sum(name.startswith("infra_") for name in tables) == 18
                assert sum(name.startswith("member_") for name in tables) == 15
                assert sum(name.startswith("crm_") for name in tables) == 8
                assert sum(name.startswith("product_") for name in tables) == 8
                assert sum(name.startswith("pay_") for name in tables) == 9
                assert sum(name.startswith("trade_") for name in tables) == 3
                assert sum(name.startswith("ai_") for name in tables) == 7
                assert sum(name.startswith("im_") for name in tables) == 8

                # system_users 联系列与头像可空无默认值
                cursor.execute(
                    "SELECT column_name, is_nullable, column_default "
                    "FROM information_schema.columns "
                    "WHERE table_schema=%s AND table_name='system_users' "
                    "AND column_name IN ('email', 'mobile', 'avatar')",
                    (db_name,),
                )
                for col_name, is_nullable, col_default in cursor.fetchall():
                    assert is_nullable == "YES", col_name
                    assert col_default is None, col_name

                # infra_file / infra_file_content 大小写敏感排序规则
                cursor.execute(
                    "SELECT table_name, column_name, collation_name "
                    "FROM information_schema.columns "
                    "WHERE table_schema=%s AND ("
                    "(table_name='infra_file' AND column_name IN ('storage_path', 'url')) OR "
                    "(table_name='infra_file_content' AND column_name='path'))",
                    (db_name,),
                )
                collations = cursor.fetchall()
                assert len(collations) == 3
                for _, _, collation in collations:
                    assert collation == "utf8mb4_bin"

                # member_address 生成列与默认地址活动唯一约束
                cursor.execute(
                    "INSERT INTO member_user "
                    "(id, mobile, status, register_ip, nickname, avatar, creator, create_time, "
                    "updater, update_time, deleted, point, tag_ids, experience, level_id, "
                    "group_id, credential_revision) VALUES "
                    "(9001, '13900009001', 1, '127.0.0.1', 'u1', '', 'test', UTC_TIMESTAMP(), "
                    "'test', UTC_TIMESTAMP(), 0, 0, '[]', 0, NULL, NULL, 1)"
                )
                cursor.execute(
                    "INSERT INTO member_address "
                    "(id, user_id, name, mobile, area_id, detail_address, default_status, "
                    "creator, create_time, updater, update_time, deleted) VALUES "
                    "(9101, 9001, 'a', '13900009001', 1, 'addr1', 1, 'test', UTC_TIMESTAMP(), "
                    "'test', UTC_TIMESTAMP(), 0)"
                )
                with pytest.raises(pymysql.err.IntegrityError):
                    cursor.execute(
                        "INSERT INTO member_address "
                        "(id, user_id, name, mobile, area_id, detail_address, default_status, "
                        "creator, create_time, updater, update_time, deleted) VALUES "
                        "(9102, 9001, 'b', '13900009001', 1, 'addr2', 1, 'test', UTC_TIMESTAMP(), "
                        "'test', UTC_TIMESTAMP(), 0)"
                    )
                cursor.execute("UPDATE member_address SET deleted=1 WHERE id=9101")
                cursor.execute(
                    "INSERT INTO member_address "
                    "(id, user_id, name, mobile, area_id, detail_address, default_status, "
                    "creator, create_time, updater, update_time, deleted) VALUES "
                    "(9102, 9001, 'b', '13900009001', 1, 'addr2', 1, 'test', UTC_TIMESTAMP(), "
                    "'test', UTC_TIMESTAMP(), 0)"
                )

            values = ConfigFactory.values()
            config_dir = tmp_path / "mysql-bootstrap-app"
            config_dir.mkdir()
            values["modules"]["enabled"] = list(DEFAULT_MODULES)
            values["server"]["reload"] = False
            values["banner"]["enabled"] = False
            values["log"].update(enable_file_overall=False, console_level="WARNING")
            models = values["config"]["models"]
            models["pay"] = json.loads(
                (root / "dushan-test/module_pay/contracts/local-config.json").read_text("utf-8")
            )
            models["pay"].update(mock_enabled=False, credentials=[])
            models["im"] = dict(ws_mode="direct", gateway_token=None, signing_secret=None)
            models["websocket"].update(
                enabled=True, transport="local", allowed_origins=["http://testserver"]
            )
            models["database"].update(
                enabled=True,
                health_check_enabled=False,
                dynamic_enabled=True,
                id_strategy="snowflake",
                snowflake_machine_id=942,
                sources=[
                    dict(
                        name="primary",
                        url=(
                            f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/"
                            f"{db_name}?charset=utf8mb4"
                        ),
                        role="primary",
                        weight=100,
                        pool=None,
                        tls=None,
                    )
                ],
            )
            models["cache"].update(
                enabled=True,
                host="127.0.0.1",
                port=resources["redis_port"],
                clients=[dict(name="default", db=0)],
            )
            models["security"].update(enabled=True, permission_cache_enabled=True)
            models["data_permission"].update(enabled=True, cache_enabled=True)
            models["protection"]["enabled"] = True
            models["qr_login"]["enabled"] = False
            models["system"].update(
                workload_credential=uuid4().hex + uuid4().hex,
                message_signing_key=uuid4().hex + uuid4().hex,
                sms_callback_token=uuid4().hex + uuid4().hex,
                refresh_cookie_secure=False,
                allowed_origins=["http://testserver"],
            )
            models["member_auth"].update(refresh_cookie_secure=False)
            (config_dir / "application.yaml").write_text(
                yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
            )

            admin_init_pwd = "Aa9!" + secrets.token_urlsafe(9)
            admin_rotated_pwd = "Bb8@" + secrets.token_urlsafe(9)
            default_secret = prepare.generate_client_secret()
            member_secret = prepare.generate_client_secret()
            origin = "https://admin.example.com"

            async def _exercise_app() -> None:
                __tracebackhide__ = True
                app = StarterServer.create_app(base_dir=config_dir, app_env="dev", environ={})
                bind_application_database(app, owned_mysql_checkout(resources, db_name))
                async with app.router.lifespan_context(app):
                    async with AsyncClient(
                        transport=ASGITransport(app=app), base_url="http://testserver"
                    ) as client:
                        # 初始化前所有种子账号均不可登录
                        for username, pwd in (
                            ("admin", "admin123"),
                            ("dushan", "admin123"),
                            ("jingli", "admin123"),
                            ("demo", "demo123456"),
                        ):
                            resp = await client.post(
                                "/admin-api/system/auth/login",
                                json={"username": username, "password": pwd},
                            )
                            _check_seed(
                                resp.json()["code"] != 0, "mysql", "login-before-activation"
                            )

                        # 执行首次独立初始化
                        admin_hash = bcrypt.hashpw(
                            admin_init_pwd.encode(), bcrypt.gensalt(rounds=12)
                        ).decode()
                        _activate_seed(
                            prepare,
                            connection,
                            dialect="mysql",
                            admin_password_hash=admin_hash,
                            default_client_secret=default_secret,
                            member_client_secret=member_secret,
                            origin=origin,
                        )

                        # 示例账号仍不可用
                        for username, pwd in (
                            ("dushan", "admin123"),
                            ("jingli", "admin123"),
                            ("demo", "demo123456"),
                        ):
                            resp = await client.post(
                                "/admin-api/system/auth/login",
                                json={"username": username, "password": pwd},
                            )
                            _check_seed(resp.json()["code"] != 0, "mysql", "disabled-login")

                        # 管理员首次登录必须改密，提供新密码后登录成功
                        require_change = await client.post(
                            "/admin-api/system/auth/login",
                            json={"username": "admin", "password": admin_init_pwd},
                        )
                        _check_seed(
                            require_change.json()["code"]
                            == ErrorCodeConstants.AUTH_PASSWORD_CHANGE_REQUIRED.code,
                            "mysql",
                            "initial-password",
                        )
                        login_ok = await client.post(
                            "/admin-api/system/auth/login",
                            json={
                                "username": "admin",
                                "password": admin_init_pwd,
                                "newPassword": admin_rotated_pwd,
                            },
                        )
                        login_body = login_ok.json()
                        _check_seed(login_body["code"] == 0, "mysql", "login")
                        client.headers["Authorization"] = (
                            "Bearer " + login_body["data"]["accessToken"]
                        )

                        # 二次初始化必须报错且不覆写已激活凭据
                        with pytest.raises(prep_mod.BootstrapError) as rejected:
                            prepare.apply_bootstrap(
                                connection,
                                dialect="mysql",
                                admin_password_hash=admin_hash,
                                default_client_secret=prepare.generate_client_secret(),
                                member_client_secret=prepare.generate_client_secret(),
                                origin="https://other.example.com",
                            )
                        _check_bootstrap_conflict(prep_mod, rejected.value, "mysql")

                        def render_replay():
                            return prepare.render_bootstrap_sql(
                                "mysql",
                                admin_password_hash=admin_hash,
                                default_client_secret=prepare.generate_client_secret(),
                                member_client_secret=prepare.generate_client_secret(),
                                origin="https://other.example.com",
                            )

                        with connection.cursor() as cur:
                            cur.execute(
                                "SELECT username, password, status FROM system_users ORDER BY id"
                            )
                            users_before_replay = cur.fetchall()
                            cur.execute(
                                "SELECT client_id, secret, logo, status "
                                "FROM system_oauth2_client ORDER BY id"
                            )
                            clients_before_replay = cur.fetchall()
                            cur.execute(
                                "SELECT config FROM infra_file_config WHERE id=10300000040001"
                            )
                            file_cfg_before_replay = cur.fetchone()[0]
                            _check_mysql_replay(cur, render_replay(), render_replay())
                            cur.execute(
                                "SELECT username, password, status FROM system_users ORDER BY id"
                            )
                            users_after_replay = cur.fetchall()
                            cur.execute(
                                "SELECT client_id, secret, logo, status "
                                "FROM system_oauth2_client ORDER BY id"
                            )
                            clients_after_replay = cur.fetchall()
                            cur.execute(
                                "SELECT config FROM infra_file_config WHERE id=10300000040001"
                            )
                            file_cfg_after_replay = cur.fetchone()[0]
                        _check_seed(
                            users_after_replay == users_before_replay, "mysql", "replay-users"
                        )
                        _check_seed(
                            clients_after_replay == clients_before_replay, "mysql", "replay-clients"
                        )
                        _check_seed(
                            file_cfg_after_replay == file_cfg_before_replay,
                            "mysql",
                            "replay-config",
                        )
                        _check_seed(
                            {row[0]: row[1] for row in clients_after_replay}
                            == {
                                "default": default_secret,
                                "member": member_secret,
                            },
                            "mysql",
                            "replay-secrets",
                        )

                        # 内置客户端原值提交、缩短有效期至 20 秒、恢复至 1800 秒且不改密钥
                        for record_id, expected_client_id, expected_secret in (
                            ("10100000080001", "default", default_secret),
                            ("10400000010001", "member", member_secret),
                        ):
                            detail_url = "/admin-api/system/oauth2/client/get"
                            params = {"id": record_id}
                            got = (await client.get(detail_url, params=params)).json()
                            _check_seed(got["code"] == 0, "mysql", "client-detail")
                            detail = got["data"]
                            _check_seed("secret" not in detail, "mysql", "client-secret-field")
                            _check_seed(
                                detail["clientId"] == expected_client_id, "mysql", "client-id"
                            )
                            _check_seed(
                                detail["logo"] == f"{origin}/favicon.ico", "mysql", "client-logo"
                            )
                            _check_seed(
                                detail["accessTokenValiditySeconds"] == 1800, "mysql", "client-ttl"
                            )
                            for ttl in (1800, 20, 1800):
                                update_body = {
                                    k: v
                                    for k, v in detail.items()
                                    if k not in {"createTime", "secret"}
                                }
                                update_body["accessTokenValiditySeconds"] = ttl
                                result = await client.put(
                                    "/admin-api/system/oauth2/client/update", json=update_body
                                )
                                _check_seed(result.json()["code"] == 0, "mysql", "client-update")
                                got = (await client.get(detail_url, params=params)).json()
                                _check_seed(got["code"] == 0, "mysql", "client-reload")
                                detail = got["data"]
                                _check_seed("secret" not in detail, "mysql", "client-secret-field")
                                _check_seed(
                                    detail["credentialRevision"]
                                    == update_body["credentialRevision"] + 1,
                                    "mysql",
                                    "client-revision",
                                )
                                _check_seed(
                                    detail["accessTokenValiditySeconds"] == ttl,
                                    "mysql",
                                    "updated-ttl",
                                )
                            with connection.cursor() as cur:
                                cur.execute(
                                    "SELECT secret, access_token_validity_seconds "
                                    "FROM system_oauth2_client WHERE id=%s",
                                    (int(record_id),),
                                )
                                stored_secret, stored_ttl = cur.fetchone()
                            _check_seed(stored_secret == expected_secret, "mysql", "stored-secret")
                            assert stored_ttl == 1800

            asyncio.run(_execute_seed(_exercise_app(), "mysql", "roundtrip"))

    @staticmethod
    def test_mysql_bootstrap_script_uses_transaction_row_count_signal_and_drops_procedure():
        """裸激活脚本仅保留 MySQL 存储过程：静态核验整批事务、FOR UPDATE、逐条 ROW_COUNT 判定、回滚与本批过程的清理顺序。"""
        __tracebackhide__ = True
        prepare = _load_docker_prepare()
        valid_hash = bcrypt.hashpw(b"Aa9!Bootstrap12", bcrypt.gensalt(rounds=12)).decode()
        default_secret = prepare.generate_client_secret()
        member_secret = prepare.generate_client_secret()

        # 1. 七方言底层 UPDATE 语句结构正确，且不含示例账号无意义空写
        for dialect in TestSqlDialectSeeds.DIALECTS:
            statements = prepare.bootstrap_statements(
                dialect,
                admin_password_hash=valid_hash,
                default_client_secret=default_secret,
                member_client_secret=member_secret,
                origin="https://admin.example.com",
            )
            _check_seed(len(statements) == 4, dialect, "bootstrap-order")
            _check_seed(
                statements[0].startswith("UPDATE infra_file_config "), dialect, "bootstrap-order"
            )
            _check_seed(
                statements[1].startswith("UPDATE system_oauth2_client "), dialect, "bootstrap-order"
            )
            _check_seed("client_id='default'" in statements[1], dialect, "bootstrap-order")
            _check_seed(
                statements[2].startswith("UPDATE system_oauth2_client "), dialect, "bootstrap-order"
            )
            _check_seed("client_id='member'" in statements[2], dialect, "bootstrap-order")
            _check_seed(
                statements[3].startswith("UPDATE system_users "), dialect, "bootstrap-order"
            )
            _check_seed(f"id={prepare.ADMIN_USER_ID}" in statements[3], dialect, "bootstrap-order")
            _check_seed(
                not any(
                    "10100000010002" in stmt and "SET password='!UNINITIALIZED!'" in stmt
                    for stmt in statements
                ),
                dialect,
                "bootstrap-order",
            )
            if dialect != "mysql":
                with pytest.raises(ValueError, match="mysql"):
                    prepare.render_bootstrap_sql(
                        dialect,
                        admin_password_hash=valid_hash,
                        default_client_secret=default_secret,
                        member_client_secret=member_secret,
                        origin="https://admin.example.com",
                    )

        # 2. MySQL 裸激活脚本静态断言（一般站点源：4 条 UPDATE 各带 ROW_COUNT() 判定）
        mysql_script = prepare.render_bootstrap_sql(
            "mysql",
            admin_password_hash=valid_hash,
            default_client_secret=default_secret,
            member_client_secret=member_secret,
            origin="https://admin.example.com",
        )
        _check_seed("\r\n" not in mysql_script, "mysql", "line-endings")
        proc, batch = _mysql_bootstrap_batch(mysql_script)
        _check_seed(
            batch[2]
            == f"CALL {proc}('{valid_hash}', '{default_secret}', '{member_secret}', @{proc}_status)",
            "mysql",
            "procedure-arguments",
        )
        lines = [line.strip() for line in mysql_script.splitlines() if line.strip()]
        _check_seed("DELIMITER $$" in lines and "DELIMITER ;" in lines, "mysql", "delimiter")
        handler = [
            "DECLARE v_committing BOOLEAN DEFAULT FALSE;",
            "DECLARE EXIT HANDLER FOR SQLEXCEPTION",
            "BEGIN",
            "IF v_committing THEN",
            "RESIGNAL;",
            "END IF;",
            "ROLLBACK;",
            "SET p_committed = 0;",
            "END;",
            "START TRANSACTION;",
        ]
        _check_seed("\n".join(handler) in "\n".join(lines), "mysql", "transaction-handler")
        _check_seed(
            lines.count("START TRANSACTION;") == lines.count("COMMIT;") == 1
            and "SET v_committing = TRUE;\nCOMMIT;\nSET p_committed = 1;" in "\n".join(lines),
            "mysql",
            "transaction-commit",
        )

        # 事务内必须先以 FOR UPDATE 锁定并核对全部初态
        tx_start = lines.index("START TRANSACTION;")
        first_update = next(i for i, line in enumerate(lines) if line.startswith("UPDATE "))
        precheck_block = "\n".join(lines[tx_start:first_update])
        _check_seed(
            "FROM infra_file_config" in precheck_block and "FOR UPDATE;" in precheck_block,
            "mysql",
            "precheck",
        )
        _check_seed("FROM system_oauth2_client" in precheck_block, "mysql", "precheck")
        _check_seed("FROM system_users" in precheck_block, "mysql", "precheck")
        _check_seed("SIGNAL SQLSTATE '45000'" in precheck_block, "mysql", "precheck")

        # 每条 UPDATE 后紧跟 IF ROW_COUNT() != 1 THEN + SIGNAL SQLSTATE '45000'
        update_indices = [i for i, line in enumerate(lines) if line.startswith("UPDATE ")]
        assert len(update_indices) == 4
        _check_seed(update_indices[-1] < lines.index("COMMIT;"), "mysql", "commit-order")
        for idx in update_indices:
            _check_seed(lines[idx + 1] == "IF ROW_COUNT() != 1 THEN", "mysql", "update-check")
            _check_seed("SIGNAL SQLSTATE '45000'" in lines[idx + 2], "mysql", "update-check")

        # 3. 当目标站点源等于基础种子默认域名（http://localhost:48080）时，须先在锁内过渡写空 JSON，
        #    避免 MySQL 未启用 CLIENT_FOUND_ROWS 时首条 UPDATE 的 ROW_COUNT() 误返回 0。
        same_origin_script = prepare.render_bootstrap_sql(
            "mysql",
            admin_password_hash=valid_hash,
            default_client_secret=default_secret,
            member_client_secret=member_secret,
            origin="http://localhost:48080",
        )
        same_proc, _ = _mysql_bootstrap_batch(same_origin_script)
        _check_seed(same_proc != proc, "mysql", "batch-identity")
        same_lines = [line.strip() for line in same_origin_script.splitlines() if line.strip()]
        same_updates = [i for i, line in enumerate(same_lines) if line.startswith("UPDATE ")]
        assert len(same_updates) == 5
        _check_seed(
            same_lines[same_updates[0]].startswith("UPDATE infra_file_config SET config='{}'"),
            "mysql",
            "update-check",
        )
        for idx in same_updates:
            _check_seed(same_lines[idx + 1] == "IF ROW_COUNT() != 1 THEN", "mysql", "update-check")
            _check_seed("SIGNAL SQLSTATE '45000'" in same_lines[idx + 2], "mysql", "update-check")

    @staticmethod
    def test_apply_bootstrap_rejects_interleaving_per_step_interruption_and_zero_row_updates(
        tmp_path,
    ):
        """执行器测试：验证双执行者交错、每步中断后重放、半初始化状态重放与零行更新均被受控处理。"""
        __tracebackhide__ = True
        prep_mod = _load_docker_prepare_module()
        prepare = prep_mod.Prepare
        hash_a = bcrypt.hashpw(b"Aa9!BatchAlpha1", bcrypt.gensalt(rounds=12)).decode()
        hash_b = bcrypt.hashpw(b"Bb8@BatchBeta22", bcrypt.gensalt(rounds=12)).decode()
        default_a, member_a = prepare.generate_client_secret(), prepare.generate_client_secret()
        default_b, member_b = prepare.generate_client_secret(), prepare.generate_client_secret()
        origin_a = "https://a.example.com"
        origin_b = "https://b.example.com"

        def _snapshot(conn: sqlite3.Connection):
            return (
                conn.execute("SELECT * FROM system_users ORDER BY id").fetchall(),
                conn.execute("SELECT * FROM system_oauth2_client ORDER BY id").fetchall(),
                conn.execute("SELECT * FROM infra_file_config ORDER BY id").fetchall(),
            )

        def _make_non_sqlite_proxy(
            sqlite_conn: sqlite3.Connection,
            *,
            on_execute=None,
            force_zero_rowcount_on_update_index: int | None = None,
            mysql_changed_rows_only: bool = False,
        ):
            class _ProxyCursor:
                def __init__(self, owner):
                    self._owner = owner
                    self._cur = owner._sq.cursor()
                    self.rowcount = -1

                def execute(self, sql: str):
                    self._owner.executed.append(sql)
                    if on_execute is not None:
                        on_execute(sql, self._owner)
                    adapted = sql[: -len(" FOR UPDATE")] if sql.endswith(" FOR UPDATE") else sql
                    if adapted.startswith("UPDATE "):
                        update_idx = self._owner.update_count
                        self._owner.update_count += 1
                        if (
                            force_zero_rowcount_on_update_index is not None
                            and update_idx == force_zero_rowcount_on_update_index
                        ):
                            self.rowcount = 0
                            return
                        if mysql_changed_rows_only and adapted.startswith(
                            "UPDATE infra_file_config SET config='"
                        ):
                            before_cfg = self._cur.execute(
                                "SELECT config FROM infra_file_config WHERE id=10300000040001"
                            ).fetchone()[0]
                            self._cur.execute(adapted)
                            actual_rc = self._cur.rowcount
                            after_cfg = self._cur.execute(
                                "SELECT config FROM infra_file_config WHERE id=10300000040001"
                            ).fetchone()[0]
                            self.rowcount = 0 if before_cfg == after_cfg else actual_rc
                            return
                    self._cur.execute(adapted)
                    self.rowcount = self._cur.rowcount

                def fetchone(self):
                    return self._cur.fetchone()

                def fetchall(self):
                    return self._cur.fetchall()

                def close(self):
                    self._cur.close()

            class _ProxyConn:
                def __init__(self, sq):
                    self._sq = sq
                    self.autocommit = False
                    self.executed: list[str] = []
                    self.update_count = 0
                    self.commits = 0
                    self.rollbacks = 0

                def cursor(self):
                    return _ProxyCursor(self)

                def commit(self):
                    self._sq.commit()
                    self.commits += 1

                def rollback(self):
                    self._sq.rollback()
                    self.rollbacks += 1

            return _ProxyConn(sqlite_conn)

        # 1a. 双执行者并发交错（SQLite 文件库 BEGIN IMMEDIATE 互斥）：A 持锁写完提交后，B 必被冲突拒绝，零混写。
        db_file = tmp_path / "interleave.sqlite3"
        init_conn = _seed_bootstrap_sqlite()
        file_seed = sqlite3.connect(db_file)
        try:
            init_conn.backup(file_seed)
            file_seed.commit()
        finally:
            init_conn.close()
            file_seed.close()

        conn_a = sqlite3.connect(db_file, timeout=5.0, isolation_level="", check_same_thread=False)
        conn_b = sqlite3.connect(db_file, timeout=5.0, isolation_level="", check_same_thread=False)
        try:
            # 确认 A 执行 BEGIN IMMEDIATE 后 B 无法抢先写入，A 提交后 B 读取到已提交态并拒绝。
            result_a = _activate_seed(
                prepare,
                conn_a,
                dialect="mysql",
                admin_password_hash=hash_a,
                default_client_secret=default_a,
                member_client_secret=member_a,
                origin=origin_a,
            )
            assert result_a.outcome == prep_mod.BootstrapOutcome.COMMITTED
            with pytest.raises(prep_mod.BootstrapPreCommitError) as err_b:
                prepare.apply_bootstrap(
                    conn_b,
                    dialect="mysql",
                    admin_password_hash=hash_b,
                    default_client_secret=default_b,
                    member_client_secret=member_b,
                    origin=origin_b,
                )
            assert err_b.value.code == prep_mod.BootstrapErrorCode.STATE_CONFLICT
            assert err_b.value.outcome == prep_mod.BootstrapOutcome.ROLLED_BACK
            assert err_b.value.retryable is False
            assert json.loads(
                conn_a.execute(
                    "SELECT config FROM infra_file_config WHERE id=10300000040001"
                ).fetchone()[0]
            ) == {"domain": origin_a}
            _check_seed(
                dict(
                    conn_a.execute("SELECT client_id, secret FROM system_oauth2_client").fetchall()
                )
                == {"default": default_a, "member": member_a},
                "mysql",
                "concurrent-clients",
            )
            _check_seed(
                conn_a.execute(
                    "SELECT password, status FROM system_users WHERE id=10100000010001"
                ).fetchone()
                == (hash_a, 1),
                "mysql",
                "concurrent-admin",
            )
        finally:
            conn_a.close()
            conn_b.close()

        # 1b. 强制按 A① -> B① -> A② -> A③ -> A④ 交错：非 SQLite 执行器先发 FOR UPDATE 锁住三表，
        #     且即使外部在 A① 后篡改了文件配置域名（模拟 B① 覆盖），A 在提交前终态核验必检出冲突并整批回滚。
        sq = _seed_bootstrap_sqlite()
        try:
            injected_b1 = {"done": False}

            def _inject_b1_after_a1(sql: str, owner):
                if (
                    not injected_b1["done"]
                    and sql.startswith("UPDATE system_oauth2_client ")
                    and "client_id='default'" in sql
                ):
                    injected_b1["done"] = True
                    # 模拟并发方 B① 在 A② 之前把 infra_file_config 域名改为 B
                    owner._sq.execute(
                        f'UPDATE infra_file_config SET config=\'{{"domain":"{origin_b}"}}\' '
                        "WHERE id=10300000040001"
                    )

            before_interleave = _snapshot(sq)
            proxy = _make_non_sqlite_proxy(sq, on_execute=_inject_b1_after_a1)
            with pytest.raises(prep_mod.BootstrapPreCommitError) as mix_err:
                prepare.apply_bootstrap(
                    proxy,
                    dialect="postgresql",
                    admin_password_hash=hash_a,
                    default_client_secret=default_a,
                    member_client_secret=member_a,
                    origin=origin_a,
                )
            assert mix_err.value.code == prep_mod.BootstrapErrorCode.FINAL_STATE_MISMATCH
            assert mix_err.value.outcome == prep_mod.BootstrapOutcome.ROLLED_BACK
            assert mix_err.value.retryable is False
            assert proxy.commits == 0 and proxy.rollbacks == 1
            assert any("FROM infra_file_config" in s and "FOR UPDATE" in s for s in proxy.executed)
            assert any(
                "FROM system_oauth2_client" in s and "FOR UPDATE" in s for s in proxy.executed
            )
            assert any("FROM system_users" in s and "FOR UPDATE" in s for s in proxy.executed)
            _check_seed(_snapshot(sq) == before_interleave, "mysql", "interleave-rollback")
        finally:
            sq.close()

        # 2a. 四步中每一步发生提交前中断：必须整批回滚（可重试），随后重放同一批次完整生效。
        for fail_step in range(4):
            sq = _seed_bootstrap_sqlite()
            try:
                before = _snapshot(sq)

                def _fail_at_step(sql: str, owner, target_step=fail_step):
                    if sql.startswith("UPDATE ") and owner.update_count == target_step:
                        raise RuntimeError(f"injected failure at step {target_step + 1}")

                failing_proxy = _make_non_sqlite_proxy(sq, on_execute=_fail_at_step)
                with pytest.raises(prep_mod.BootstrapPreCommitError) as step_err:
                    prepare.apply_bootstrap(
                        failing_proxy,
                        dialect="mysql",
                        admin_password_hash=hash_a,
                        default_client_secret=default_a,
                        member_client_secret=member_a,
                        origin=origin_a,
                    )
                assert step_err.value.code == prep_mod.BootstrapErrorCode.PRE_COMMIT_FAILED
                assert step_err.value.outcome == prep_mod.BootstrapOutcome.ROLLED_BACK
                assert step_err.value.retryable is True
                assert failing_proxy.rollbacks == 1 and failing_proxy.commits == 0
                _check_seed(_snapshot(sq) == before, "mysql", "failure-rollback")

                replay_proxy = _make_non_sqlite_proxy(sq)
                replay_res = _activate_seed(
                    prepare,
                    replay_proxy,
                    dialect="mysql",
                    admin_password_hash=hash_a,
                    default_client_secret=default_a,
                    member_client_secret=member_a,
                    origin=origin_a,
                )
                assert replay_res.outcome == prep_mod.BootstrapOutcome.COMMITTED
                assert replay_proxy.commits == 1
            finally:
                sq.close()

        # 2b. 半初始化残留状态（仅改域名 / 仅激活 default / 激活 default+member / 仅激活 member / 启用示例用户 / 缺文件配置）：
        #     无论重放同一批次还是新批次，均被显式拒绝且零写入。
        partial_mutations = (
            (
                "only_file_config_changed",
                (
                    f'UPDATE infra_file_config SET config=\'{{"domain":"{origin_a}"}}\' '
                    "WHERE id=10300000040001",
                ),
            ),
            (
                "file_and_default_activated",
                (
                    f'UPDATE infra_file_config SET config=\'{{"domain":"{origin_a}"}}\' '
                    "WHERE id=10300000040001",
                    f"UPDATE system_oauth2_client SET secret='{default_a}', status=1 "
                    "WHERE client_id='default'",
                ),
            ),
            (
                "file_default_member_activated",
                (
                    f'UPDATE infra_file_config SET config=\'{{"domain":"{origin_a}"}}\' '
                    "WHERE id=10300000040001",
                    f"UPDATE system_oauth2_client SET secret='{default_a}', status=1 "
                    "WHERE client_id='default'",
                    f"UPDATE system_oauth2_client SET secret='{member_a}', status=1 "
                    "WHERE client_id='member'",
                ),
            ),
            (
                "only_member_activated",
                (
                    f"UPDATE system_oauth2_client SET secret='{member_a}', status=1 "
                    "WHERE client_id='member'",
                ),
            ),
            (
                "example_user_enabled",
                ("UPDATE system_users SET status=1 WHERE id=10100000010002",),
            ),
            (
                "file_config_missing",
                ("DELETE FROM infra_file_config WHERE id=10300000040001",),
            ),
        )
        for label, mutations in partial_mutations:
            sq = _seed_bootstrap_sqlite()
            try:
                for sql in mutations:
                    sq.execute(sql)
                sq.commit()
                before = _snapshot(sq)
                # 同批次重放与异批次重放均必须显式拒绝
                for replay_args in (
                    (hash_a, default_a, member_a, origin_a),
                    (hash_b, default_b, member_b, origin_b),
                ):
                    with pytest.raises(prep_mod.BootstrapPreCommitError) as partial_err:
                        prepare.apply_bootstrap(
                            sq,
                            dialect="mysql",
                            admin_password_hash=replay_args[0],
                            default_client_secret=replay_args[1],
                            member_client_secret=replay_args[2],
                            origin=replay_args[3],
                        )
                    assert partial_err.value.code == prep_mod.BootstrapErrorCode.STATE_CONFLICT, (
                        label
                    )
                    assert partial_err.value.outcome == prep_mod.BootstrapOutcome.ROLLED_BACK, label
                    assert partial_err.value.retryable is False, label
                    _check_seed(_snapshot(sq) == before, "mysql", "partial-rollback")
            finally:
                sq.close()

        # 3a. 任意一条 UPDATE 返回零行更新时，必须显式报 BOOTSTRAP_ROWCOUNT_MISMATCH 并完整回滚。
        for zero_step in range(4):
            sq = _seed_bootstrap_sqlite()
            try:
                before = _snapshot(sq)
                zero_proxy = _make_non_sqlite_proxy(
                    sq, force_zero_rowcount_on_update_index=zero_step
                )
                with pytest.raises(prep_mod.BootstrapPreCommitError) as zero_err:
                    prepare.apply_bootstrap(
                        zero_proxy,
                        dialect="mysql",
                        admin_password_hash=hash_a,
                        default_client_secret=default_a,
                        member_client_secret=member_a,
                        origin=origin_a,
                    )
                assert zero_err.value.code == prep_mod.BootstrapErrorCode.ROWCOUNT_MISMATCH, (
                    zero_step
                )
                assert zero_err.value.outcome == prep_mod.BootstrapOutcome.ROLLED_BACK, zero_step
                assert zero_err.value.retryable is False, zero_step
                assert zero_proxy.commits == 0 and zero_proxy.rollbacks == 1
                _check_seed(_snapshot(sq) == before, "mysql", "zero-rollback")
            finally:
                sq.close()

        # 3b. MySQL 无 CLIENT_FOUND_ROWS 语义下，目标站点源等于基础种子默认域名（http://localhost:48080）时仍能一次提交。
        sq = _seed_bootstrap_sqlite()
        try:
            mysql_same_origin_proxy = _make_non_sqlite_proxy(sq, mysql_changed_rows_only=True)
            res_same = _activate_seed(
                prepare,
                mysql_same_origin_proxy,
                dialect="mysql",
                admin_password_hash=hash_a,
                default_client_secret=default_a,
                member_client_secret=member_a,
                origin="http://localhost:48080",
            )
            assert res_same.outcome == prep_mod.BootstrapOutcome.COMMITTED
            assert mysql_same_origin_proxy.commits == 1
        finally:
            sq.close()

    @staticmethod
    def test_apply_bootstrap_enforces_cross_driver_transactions_and_complete_prechecks():
        """验证跨驱动事务边界（PEP-249/PyMySQL/SQLite/DM）及示例用户、文件配置完整前置校验。"""
        __tracebackhide__ = True
        prep_mod = _load_docker_prepare_module()
        prepare = prep_mod.Prepare
        valid_hash = bcrypt.hashpw(b"Aa9!TxGuard12", bcrypt.gensalt(rounds=12)).decode()
        default_secret = prepare.generate_client_secret()
        member_secret = prepare.generate_client_secret()
        origin = "https://admin.example.com"

        class _StrictPep249Cursor:
            def __init__(self, wrapper):
                self._wrapper = wrapper
                self._inner = wrapper._sqlite.cursor()
                self.rowcount = -1

            def execute(self, sql: str):
                self._wrapper.executed.append(sql)
                upper = sql.strip().upper()
                if upper == "BEGIN":
                    if self._wrapper.in_tx:
                        raise RuntimeError("隐式事务已开启，禁止重复发送 BEGIN")
                    self._inner.execute("BEGIN")
                    self._wrapper.begins += 1
                    self._wrapper.in_tx = True
                    return
                if upper == "COMMIT":
                    self._wrapper.commit()
                    return
                if upper == "ROLLBACK":
                    self._wrapper.rollback()
                    return
                if not self._wrapper.autocommit and not self._wrapper.in_tx:
                    self._wrapper.in_tx = True
                if (
                    self._wrapper.fail_on_substring is not None
                    and self._wrapper.fail_on_substring in sql
                ):
                    raise RuntimeError("模拟事务中途失败")
                adapted = sql[: -len(" FOR UPDATE")] if sql.endswith(" FOR UPDATE") else sql
                self._inner.execute(adapted)
                self.rowcount = self._inner.rowcount

            def fetchone(self):
                return self._inner.fetchone()

            def fetchall(self):
                return self._inner.fetchall()

            def close(self):
                self._inner.close()

        class _StrictPep249Connection:
            """模拟 psycopg2/psycopg/dmPython 行为：autocommit=False 时首条 SELECT 即开启隐式事务。"""

            def __init__(
                self,
                sqlite_conn: sqlite3.Connection,
                *,
                autocommit: bool,
                fail_on_substring: str | None = None,
            ):
                self._sqlite = sqlite_conn
                self.autocommit = autocommit
                self.fail_on_substring = fail_on_substring
                self.in_tx = False
                self.begins = 0
                self.commits = 0
                self.rollbacks = 0
                self.executed: list[str] = []

            def cursor(self):
                return _StrictPep249Cursor(self)

            def commit(self):
                self._sqlite.commit()
                self.commits += 1
                self.in_tx = False

            def rollback(self):
                self._sqlite.rollback()
                self.rollbacks += 1
                self.in_tx = False

        class _FakePyMySqlAutocommitConnection(_StrictPep249Connection):
            """模拟 PyMySQL(autocommit=True)：get_autocommit() 返回 True，autocommit 为可调用方法。"""

            def __init__(self, sqlite_conn: sqlite3.Connection):
                super().__init__(sqlite_conn, autocommit=True)
                self._ac = True

            def get_autocommit(self) -> bool:
                return self._ac

            def autocommit(self, value: bool) -> None:
                self._ac = bool(value)

        # 1. PEP-249 autocommit=False：首次不发冲突 BEGIN，提交后无悬空事务；重复拒绝必须回滚读事务
        raw_sqlite = _seed_bootstrap_sqlite()
        try:
            pep_conn = _StrictPep249Connection(raw_sqlite, autocommit=False)
            _activate_seed(
                prepare,
                pep_conn,
                dialect="mysql",
                admin_password_hash=valid_hash,
                default_client_secret=default_secret,
                member_client_secret=member_secret,
                origin=origin,
            )
            assert pep_conn.begins == 0
            assert pep_conn.commits == 1
            assert pep_conn.rollbacks == 0
            assert pep_conn.in_tx is False

            with pytest.raises(RuntimeError):
                prepare.apply_bootstrap(
                    pep_conn,
                    dialect="mysql",
                    admin_password_hash=valid_hash,
                    default_client_secret=prepare.generate_client_secret(),
                    member_client_secret=prepare.generate_client_secret(),
                    origin="https://second.example.com",
                )
            assert pep_conn.rollbacks == 1
            assert pep_conn.in_tx is False
        finally:
            raw_sqlite.close()

        # 2. PyMySQL autocommit=True：在首条 SELECT 前发 BEGIN，成功发 COMMIT，失败发 ROLLBACK
        raw_sqlite = _seed_bootstrap_sqlite(isolation_level=None)
        try:
            pymysql_conn = _FakePyMySqlAutocommitConnection(raw_sqlite)
            _activate_seed(
                prepare,
                pymysql_conn,
                dialect="mysql",
                admin_password_hash=valid_hash,
                default_client_secret=default_secret,
                member_client_secret=member_secret,
                origin=origin,
            )
            _check_seed(pymysql_conn.executed[0] == "BEGIN", "mysql", "begin")
            assert pymysql_conn.begins == 1
            _check_seed(pymysql_conn.executed[-1] == "COMMIT", "mysql", "commit")
            assert pymysql_conn.commits == 1
            assert pymysql_conn.in_tx is False
            pymysql_conn.executed.clear()

            with pytest.raises(prep_mod.BootstrapPreCommitError) as conflict:
                prepare.apply_bootstrap(
                    pymysql_conn,
                    dialect="mysql",
                    admin_password_hash=valid_hash,
                    default_client_secret=prepare.generate_client_secret(),
                    member_client_secret=prepare.generate_client_secret(),
                    origin="https://second.example.com",
                )
            _check_bootstrap_conflict(prep_mod, conflict.value, "mysql")
            _check_seed(
                pymysql_conn.executed[0] == "BEGIN" and pymysql_conn.executed[-1] == "ROLLBACK",
                "mysql",
                "replay-transaction",
            )
            assert pymysql_conn.rollbacks == 1
            assert pymysql_conn.in_tx is False
        finally:
            raw_sqlite.close()

        # 3. 达梦 autocommit=True 立即前置拒绝且零语句执行；autocommit=False 中途失败完整回滚
        raw_sqlite = _seed_bootstrap_sqlite()
        try:
            dm_ac = _StrictPep249Connection(raw_sqlite, autocommit=True)
            with pytest.raises(RuntimeError, match="自动提交"):
                prepare.apply_bootstrap(
                    dm_ac,
                    dialect="dm",
                    admin_password_hash=valid_hash,
                    default_client_secret=default_secret,
                    member_client_secret=member_secret,
                    origin=origin,
                )
            _check_seed(dm_ac.executed == [], "dm", "autocommit")

            dm_tx = _StrictPep249Connection(
                raw_sqlite, autocommit=False, fail_on_substring="client_id='member'"
            )
            with pytest.raises(RuntimeError) as dm_exc:
                prepare.apply_bootstrap(
                    dm_tx,
                    dialect="dm",
                    admin_password_hash=valid_hash,
                    default_client_secret=default_secret,
                    member_client_secret=member_secret,
                    origin=origin,
                )
            assert dm_exc.value.__cause__ is not None
            _check_seed("模拟事务中途失败" in str(dm_exc.value.__cause__), "dm", "driver-cause")
            assert dm_tx.rollbacks == 1
            assert dm_tx.in_tx is False
            # 回滚后 default 与 infra_file_config 均未残留修改
            default_row = raw_sqlite.execute(
                "SELECT secret, status FROM system_oauth2_client WHERE client_id='default'"
            ).fetchone()
            _check_seed(default_row == (prepare.UNINITIALIZED_SENTINEL, 0), "dm", "rollback-secret")
        finally:
            raw_sqlite.close()

        # 4. SQLite 全部隔离与 PEP-249 模式（legacy default/autocommit 及 Python 3.12 autocommit=False）
        for iso in ("", None):
            sq = _seed_bootstrap_sqlite(isolation_level=iso)
            try:
                _activate_seed(
                    prepare,
                    sq,
                    dialect="mysql",
                    admin_password_hash=valid_hash,
                    default_client_secret=default_secret,
                    member_client_secret=member_secret,
                    origin=origin,
                )
                assert not sq.in_transaction
                with pytest.raises(RuntimeError):
                    prepare.apply_bootstrap(
                        sq,
                        dialect="mysql",
                        admin_password_hash=valid_hash,
                        default_client_secret=prepare.generate_client_secret(),
                        member_client_secret=prepare.generate_client_secret(),
                        origin="https://second.example.com",
                    )
                assert not sq.in_transaction
            finally:
                sq.close()

        # 4b. Python 3.12+ 官方 PEP-249 autocommit=False 模式（连接后 in_transaction 恒为 True）
        pep_sq = sqlite3.connect(":memory:", autocommit=False)
        try:
            seed_source = _seed_bootstrap_sqlite()
            try:
                seed_source.backup(pep_sq)
            finally:
                seed_source.close()
            pep_sq.commit()
            assert pep_sq.autocommit is False
            assert pep_sq.in_transaction is True
            _activate_seed(
                prepare,
                pep_sq,
                dialect="mysql",
                admin_password_hash=valid_hash,
                default_client_secret=default_secret,
                member_client_secret=member_secret,
                origin=origin,
            )
            _check_seed(
                pep_sq.execute(
                    "SELECT status, password FROM system_users WHERE id=10100000010001"
                ).fetchone()
                == (1, valid_hash),
                "mysql",
                "committed-password",
            )
            with pytest.raises(RuntimeError):
                prepare.apply_bootstrap(
                    pep_sq,
                    dialect="mysql",
                    admin_password_hash=valid_hash,
                    default_client_secret=prepare.generate_client_secret(),
                    member_client_secret=prepare.generate_client_secret(),
                    origin="https://second.example.com",
                )
            _check_seed(
                pep_sq.execute(
                    "SELECT secret FROM system_oauth2_client WHERE client_id='default'"
                ).fetchone()
                == (default_secret,),
                "mysql",
                "stored-secret",
            )
        finally:
            pep_sq.close()

        # 4c. Python 3.12+ autocommit=False 中途前置拒绝时必须回滚且保留零修改
        pep_sq_fail = sqlite3.connect(":memory:", autocommit=False)
        try:
            seed_source = _seed_bootstrap_sqlite()
            try:
                seed_source.backup(pep_sq_fail)
            finally:
                seed_source.close()
            pep_sq_fail.execute("DELETE FROM infra_file_config WHERE id=10300000040001")
            pep_sq_fail.commit()
            with pytest.raises(RuntimeError):
                prepare.apply_bootstrap(
                    pep_sq_fail,
                    dialect="mysql",
                    admin_password_hash=valid_hash,
                    default_client_secret=default_secret,
                    member_client_secret=member_secret,
                    origin=origin,
                )
            assert pep_sq_fail.execute(
                "SELECT status FROM system_users WHERE id=10100000010001"
            ).fetchone() == (0,)
        finally:
            pep_sq_fail.close()

        # 5. 前置校验：示例用户被提前启用时拒绝且零写入
        sq = _seed_bootstrap_sqlite()
        try:
            sq.execute("UPDATE system_users SET status=1 WHERE id=10100000010002")
            sq.commit()
            with pytest.raises(RuntimeError):
                prepare.apply_bootstrap(
                    sq,
                    dialect="mysql",
                    admin_password_hash=valid_hash,
                    default_client_secret=default_secret,
                    member_client_secret=member_secret,
                    origin=origin,
                )
            assert sq.execute(
                "SELECT status FROM system_users WHERE id=10100000010001"
            ).fetchone() == (0,)
        finally:
            sq.close()

        # 6. 前置校验：infra_file_config 缺失时拒绝且零写入
        sq = _seed_bootstrap_sqlite()
        try:
            sq.execute("DELETE FROM infra_file_config WHERE id=10300000040001")
            sq.commit()
            with pytest.raises(RuntimeError):
                prepare.apply_bootstrap(
                    sq,
                    dialect="mysql",
                    admin_password_hash=valid_hash,
                    default_client_secret=default_secret,
                    member_client_secret=member_secret,
                    origin=origin,
                )
            assert sq.execute(
                "SELECT status FROM system_users WHERE id=10100000010001"
            ).fetchone() == (0,)
        finally:
            sq.close()

        # 7. 和多库测试共用部署桥接器。SQLite 只模拟驱动、会话模式查询与行锁语法。
        async def _verify_async_bridge():
            __tracebackhide__ = True
            engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            try:
                async with engine.begin() as conn:
                    for stmt in (
                        "CREATE TABLE system_users (id INTEGER PRIMARY KEY, username TEXT NOT NULL, password TEXT NOT NULL, status INTEGER NOT NULL, must_change_password INTEGER NOT NULL DEFAULT 0, avatar TEXT, deleted INTEGER NOT NULL DEFAULT 0)",
                        "CREATE TABLE system_oauth2_client (id INTEGER PRIMARY KEY, client_id TEXT NOT NULL UNIQUE, secret TEXT NOT NULL, logo TEXT NOT NULL, status INTEGER NOT NULL, deleted INTEGER NOT NULL DEFAULT 0)",
                        "CREATE TABLE infra_file_config (id INTEGER PRIMARY KEY, storage INTEGER NOT NULL, config TEXT NOT NULL, deleted INTEGER NOT NULL DEFAULT 0)",
                    ):
                        await conn.exec_driver_sql(stmt)
                    for uid, uname in (
                        (10100000010001, "admin"),
                        (10100000010002, "dushan"),
                        (10100000010003, "jingli"),
                        (10100000010004, "demo"),
                    ):
                        await conn.exec_driver_sql(
                            f"INSERT INTO system_users VALUES ({uid}, '{uname}', '!UNINITIALIZED!', 0, 1, NULL, 0)"
                        )
                    await conn.exec_driver_sql(
                        "INSERT INTO system_oauth2_client VALUES (10100000080001, 'default', '!UNINITIALIZED!', 'https://localhost/favicon.ico', 0, 0)"
                    )
                    await conn.exec_driver_sql(
                        "INSERT INTO system_oauth2_client VALUES (10400000010001, 'member', '!UNINITIALIZED!', 'https://localhost/favicon.ico', 0, 0)"
                    )
                    await conn.exec_driver_sql(
                        'INSERT INTO infra_file_config VALUES (10300000040001, 1, \'{"domain":"http://localhost:48080"}\', 0)'
                    )

                async with asyncio.timeout(20), engine.connect() as conn:
                    steps = []

                    async def begin():
                        await conn.begin()
                        await conn.exec_driver_sql("BEGIN")
                        steps.append("begin")

                    async def execute(statement, *, execution_options):
                        if statement == "SELECT @@autocommit":
                            steps.append("mode")
                            statement = f"SELECT {server_mode}"
                        else:
                            steps.append("update" if statement.startswith("UPDATE ") else "read")
                        return await conn.exec_driver_sql(
                            statement.removesuffix(" FOR UPDATE"),
                            execution_options=execution_options,
                        )

                    driver = SimpleNamespace(autocommit=False)
                    adapter = SimpleNamespace(
                        dialect=SimpleNamespace(name="mysql"),
                        get_raw_connection=AsyncMock(
                            return_value=SimpleNamespace(dbapi_connection=driver)
                        ),
                        begin=begin,
                        exec_driver_sql=execute,
                        invalidated=False,
                        in_transaction=conn.in_transaction,
                        commit=conn.commit,
                        rollback=conn.rollback,
                    )
                    bridge = prep_mod._AsyncBootstrapConnectionBridge(
                        adapter, asyncio.get_running_loop()
                    )
                    params = dict(
                        dialect="mysql",
                        admin_password_hash=valid_hash,
                        default_client_secret=default_secret,
                        member_client_secret=member_secret,
                        origin=origin,
                    )
                    server_mode = 1
                    with pytest.raises(prep_mod.BootstrapPreCommitError) as mode_error:
                        await asyncio.to_thread(prepare.apply_bootstrap, bridge, **params)
                    assert mode_error.value.code == prep_mod.BootstrapErrorCode.TX_MODE_UNKNOWN
                    assert mode_error.value.outcome == prep_mod.BootstrapOutcome.NOT_EXECUTED
                    assert mode_error.value.retryable is False
                    assert steps == ["begin", "mode"]
                    await conn.rollback()

                    server_mode = 0
                    steps.clear()
                    await asyncio.to_thread(_activate_seed, prepare, bridge, **params)
                    assert steps[:3] == ["begin", "mode", "read"]
                    assert steps.count("update") == 4
                    assert not conn.in_transaction()
                    steps.clear()
                    with pytest.raises(prep_mod.BootstrapPreCommitError) as second:
                        await asyncio.to_thread(
                            prepare.apply_bootstrap,
                            bridge,
                            dialect="mysql",
                            admin_password_hash=valid_hash,
                            default_client_secret=prepare.generate_client_secret(),
                            member_client_secret=prepare.generate_client_secret(),
                            origin="https://other.example.com",
                        )
                    _check_bootstrap_conflict(prep_mod, second.value, "mysql")
                    assert steps[:3] == ["begin", "mode", "read"] and "update" not in steps
                    assert not conn.in_transaction()
            finally:
                await engine.dispose()

        asyncio.run(_verify_async_bridge())

    @staticmethod
    def test_apply_bootstrap_requires_explicit_tx_mode_and_separates_commit_cleanup_errors(
        tmp_path,
    ):
        """要求驱动给出明确布尔事务模式，并拆分提交前错误、提交结果未知与提交后释放错误。"""
        __tracebackhide__ = True
        prep_mod = _load_docker_prepare_module()
        prepare = prep_mod.Prepare
        valid_hash = bcrypt.hashpw(b"Aa9!TxMode99", bcrypt.gensalt(rounds=12)).decode()
        default_secret = prepare.generate_client_secret()
        member_secret = prepare.generate_client_secret()
        origin = "https://admin.example.com"

        # 1. 驱动未声明明确布尔事务模式时，在调用 cursor() 前即报错，零语句执行。
        class _NoModeConn:
            def __init__(self):
                self.cursor_calls = 0

            def cursor(self):
                self.cursor_calls += 1
                raise AssertionError("事务模式未知时不得获取游标")

        class _CallableAutocommitOnlyConn(_NoModeConn):
            def autocommit(self, _value: bool) -> None:
                return None

        class _NonBoolAttrConn(_NoModeConn):
            def __init__(self, value):
                super().__init__()
                self.autocommit = value

        class _NonBoolGetterConn(_NoModeConn):
            def __init__(self, value):
                super().__init__()
                self._value = value

            def get_autocommit(self):
                return self._value

        for bad_conn in (
            _NoModeConn(),
            _CallableAutocommitOnlyConn(),
            _NonBoolAttrConn(0),
            _NonBoolAttrConn(1),
            _NonBoolAttrConn(None),
            _NonBoolAttrConn("false"),
            _NonBoolGetterConn(0),
            _NonBoolGetterConn(None),
        ):
            with pytest.raises(prep_mod.BootstrapPreCommitError) as mode_err:
                prepare.apply_bootstrap(
                    bad_conn,
                    dialect="mysql",
                    admin_password_hash=valid_hash,
                    default_client_secret=default_secret,
                    member_client_secret=member_secret,
                    origin=origin,
                )
            assert mode_err.value.code == prep_mod.BootstrapErrorCode.TX_MODE_UNKNOWN
            assert mode_err.value.outcome == prep_mod.BootstrapOutcome.NOT_EXECUTED
            assert mode_err.value.retryable is False
            assert bad_conn.cursor_calls == 0

        # 辅助模拟连接：支持分别注入提交前错误、回滚错误、提交超时（实际已提交/未提交）与游标释放错误。
        class _FaultConn:
            def __init__(
                self,
                sq: sqlite3.Connection,
                *,
                commit_behavior: str = "ok",
                fail_on_update: bool = False,
                fail_rollback: bool = False,
                fail_close: bool = False,
            ):
                self._sq = sq
                self.autocommit = False
                self._commit_behavior = commit_behavior
                self._fail_on_update = fail_on_update
                self._fail_rollback = fail_rollback
                self._fail_close = fail_close
                self.updates = 0
                self.commits = 0
                self.rollbacks = 0

            def cursor(self):
                parent = self

                class _Cur:
                    def __init__(self):
                        self._c = parent._sq.cursor()
                        self.rowcount = -1

                    def execute(self, sql: str):
                        if sql.startswith("UPDATE "):
                            parent.updates += 1
                        if parent._fail_on_update and sql.startswith("UPDATE system_users "):
                            raise RuntimeError("transient db error before commit")
                        adapted = sql[: -len(" FOR UPDATE")] if sql.endswith(" FOR UPDATE") else sql
                        self._c.execute(adapted)
                        self.rowcount = self._c.rowcount

                    def fetchone(self):
                        return self._c.fetchone()

                    def fetchall(self):
                        return self._c.fetchall()

                    def close(self):
                        self._c.close()
                        if parent._fail_close:
                            raise RuntimeError("cursor close failed")

                return _Cur()

            def commit(self):
                self.commits += 1
                if self._commit_behavior == "ok":
                    self._sq.commit()
                elif self._commit_behavior == "timeout_after_commit":
                    self._sq.commit()
                    raise TimeoutError("commit ack timed out")
                elif self._commit_behavior == "timeout_before_commit":
                    self._sq.rollback()
                    raise TimeoutError("commit connection dropped")
                elif self._commit_behavior == "in_flight":
                    raise TimeoutError("commit still pending")
                else:
                    raise AssertionError(self._commit_behavior)

            def rollback(self):
                self.rollbacks += 1
                if self._fail_rollback:
                    raise RuntimeError("rollback transport failed")
                self._sq.rollback()

        class _ReadbackMirror:
            def __init__(self, sq: sqlite3.Connection):
                self._sq = sq
                self.closed = False
                self.reads = 0

            def cursor(self):
                self.reads += 1
                return self._sq.cursor()

            def close(self):
                self._sq.close()
                self.closed = True

        # 2. 提交前失败且回滚失败 -> outcome=UNKNOWN, retryable=False，保留回滚错误。
        sq = _seed_bootstrap_sqlite()
        try:
            conn = _FaultConn(sq, fail_on_update=True, fail_rollback=True)
            with pytest.raises(prep_mod.BootstrapPreCommitError) as rb_err:
                prepare.apply_bootstrap(
                    conn,
                    dialect="mysql",
                    admin_password_hash=valid_hash,
                    default_client_secret=default_secret,
                    member_client_secret=member_secret,
                    origin=origin,
                )
            assert rb_err.value.code == prep_mod.BootstrapErrorCode.ROLLBACK_FAILED
            assert rb_err.value.outcome == prep_mod.BootstrapOutcome.UNKNOWN
            assert rb_err.value.retryable is False
            assert rb_err.value.rollback_error is not None
            assert conn.commits == 0 and conn.rollbacks == 1
        finally:
            sq.close()

        # 3a. 独立连接能确认本批终态，读到初态时无法区分原事务已回滚和提交仍在途。
        for behavior in ("timeout_after_commit", "timeout_before_commit", "in_flight"):
            db_file = tmp_path / f"{behavior}.sqlite3"
            with (
                closing(_seed_bootstrap_sqlite()) as seed,
                closing(sqlite3.connect(db_file)) as sq,
                closing(sqlite3.connect(db_file)) as reader,
            ):
                seed.backup(sq)
                conn = _FaultConn(sq, commit_behavior=behavior)
                mirror = _ReadbackMirror(reader)
                with pytest.raises(prep_mod.BootstrapCommitOutcomeError) as commit_error:
                    prepare.apply_bootstrap(
                        conn,
                        dialect="mysql",
                        admin_password_hash=valid_hash,
                        default_client_secret=default_secret,
                        member_client_secret=member_secret,
                        origin=origin,
                        readback_connection_factory=lambda: mirror,
                    )
                error = commit_error.value
                if behavior == "timeout_after_commit":
                    assert error.code == prep_mod.BootstrapErrorCode.COMMIT_CONFIRMED_AFTER_ERROR
                    assert error.outcome == prep_mod.BootstrapOutcome.COMMITTED
                else:
                    assert error.code == prep_mod.BootstrapErrorCode.COMMIT_OUTCOME_UNKNOWN
                    assert error.outcome == prep_mod.BootstrapOutcome.UNKNOWN
                assert error.retryable is False
                assert error.cleanup_error is None
                assert sq.in_transaction == (behavior == "in_flight")
                assert conn.updates == 4 and conn.commits == 1 and conn.rollbacks == 0
                assert mirror.reads == 1 and mirror.closed is True

        # 3b. 提交超时且无独立回读连接或回读失败 -> 报告仍未知，不可重试。
        for rb_factory in (None, lambda: (_ for _ in ()).throw(OSError("readback unreachable"))):
            sq = _seed_bootstrap_sqlite()
            try:
                conn = _FaultConn(sq, commit_behavior="timeout_after_commit")
                with pytest.raises(prep_mod.BootstrapCommitOutcomeError) as unknown_err:
                    prepare.apply_bootstrap(
                        conn,
                        dialect="mysql",
                        admin_password_hash=valid_hash,
                        default_client_secret=default_secret,
                        member_client_secret=member_secret,
                        origin=origin,
                        readback_connection_factory=rb_factory,
                    )
                assert unknown_err.value.code == prep_mod.BootstrapErrorCode.COMMIT_OUTCOME_UNKNOWN
                assert unknown_err.value.outcome == prep_mod.BootstrapOutcome.UNKNOWN
                assert unknown_err.value.retryable is False
                assert conn.updates == 4 and conn.commits == 1 and conn.rollbacks == 0
            finally:
                sq.close()

        # 4a. 确认提交后关闭游标失败 -> 抛出专用清理异常，保留已提交主结果与受控错误码，禁止重试。
        sq = _seed_bootstrap_sqlite()
        try:
            conn = _FaultConn(sq, commit_behavior="ok", fail_close=True)
            with pytest.raises(prep_mod.BootstrapPostCommitCleanupError) as cleanup_err:
                prepare.apply_bootstrap(
                    conn,
                    dialect="mysql",
                    admin_password_hash=valid_hash,
                    default_client_secret=default_secret,
                    member_client_secret=member_secret,
                    origin=origin,
                )
            assert cleanup_err.value.code == prep_mod.BootstrapErrorCode.POST_COMMIT_CLEANUP_FAILED
            assert cleanup_err.value.outcome == prep_mod.BootstrapOutcome.COMMITTED
            assert cleanup_err.value.retryable is False
            assert cleanup_err.value.primary_result.outcome == prep_mod.BootstrapOutcome.COMMITTED
            assert cleanup_err.value.primary_result.origin == origin
            assert isinstance(cleanup_err.value.cleanup_error, RuntimeError)
            assert conn.commits == 1 and conn.rollbacks == 0
        finally:
            sq.close()

        # 4b. 提交前失败叠加游标关闭失败 -> 不得覆盖主异常，清理异常附在 cleanup_error。
        sq = _seed_bootstrap_sqlite()
        try:
            conn = _FaultConn(sq, fail_on_update=True, fail_close=True)
            with pytest.raises(prep_mod.BootstrapPreCommitError) as pre_and_close_err:
                prepare.apply_bootstrap(
                    conn,
                    dialect="mysql",
                    admin_password_hash=valid_hash,
                    default_client_secret=default_secret,
                    member_client_secret=member_secret,
                    origin=origin,
                )
            assert pre_and_close_err.value.code == prep_mod.BootstrapErrorCode.PRE_COMMIT_FAILED
            assert pre_and_close_err.value.outcome == prep_mod.BootstrapOutcome.ROLLED_BACK
            assert pre_and_close_err.value.retryable is True
            assert isinstance(pre_and_close_err.value.cleanup_error, RuntimeError)
        finally:
            sq.close()

    @staticmethod
    def test_prepare_validators_match_backend_production_contracts(tmp_path, monkeypatch):
        """prepare.py 的客户端密钥、bcrypt 哈希与站点源校验不得弱于后端生产契约。"""
        from framework.common.utils.validation_utils import ValidationUtils
        from module_infra.framework.file.core.client.db.db_file_client_config import (
            DBFileClientConfig,
        )

        __tracebackhide__ = True
        prepare = _load_docker_prepare()
        real_hash = bcrypt.hashpw(b"Aa9!ValidPass12", bcrypt.gensalt(rounds=12)).decode()
        real_default = prepare.generate_client_secret()
        real_member = prepare.generate_client_secret()

        # 1. 客户端密钥复杂度：至少包含大小写字母、数字、符号中的 3 类
        for weak_secret in ("a" * 32, "A" * 32, "1" * 32, "aA" * 16, "a1" * 16):
            with pytest.raises(ValueError):
                prepare.bootstrap_statements(
                    "mysql",
                    admin_password_hash=real_hash,
                    default_client_secret=weak_secret,
                    member_client_secret=real_member,
                    origin="https://admin.example.com",
                )

        # 2. bcrypt 哈希末位盐字符校验与 PasswordEncoder.is_valid_hash 一致
        bad_salt_hash = "$2b$12$" + ("a" * 21) + "X" + ("b" * 31)
        assert not PasswordEncoder.is_valid_hash(bad_salt_hash)
        with pytest.raises(ValueError):
            prepare.bootstrap_statements(
                "mysql",
                admin_password_hash=bad_salt_hash,
                default_client_secret=real_default,
                member_client_secret=real_member,
                origin="https://admin.example.com",
            )

        # 3. 站点源禁止控制字符（含 C1）、反斜杠、空查询/片段、空端口及非法主机名
        for bad_origin in (
            "https://admin.example.com\x07",
            "https://admin.example.com\x00",
            "https://admin.example.com\x1f",
            "https://admin.example.com\x7f",
            "https://example.com\x80",
            "https://example.com\x9f",
            "https://admin.example.com\\",
            "https://admin.example.com:99999",
            "https://admin.example.com:abc",
            "https://admin.example.com:",
            "http://[::1]:",
            "https://admin.example.com/?",
            "https://admin.example.com/#",
            "https://admin.example.com?",
            "https://admin.example.com#",
            "https://a<b>c.com",
            "https://a|b.com",
            "https://a^b.com",
            "https://a%zz.com",
            "https://a%20b.com",
            "https://999.999.999.999",
        ):
            with pytest.raises(ValueError, match="."):
                prepare.bootstrap_statements(
                    "mysql",
                    admin_password_hash=real_hash,
                    default_client_secret=real_default,
                    member_client_secret=real_member,
                    origin=bad_origin,
                )

        # 4. 大写协议头与主机名规范化为小写，避免 refresh_cookie_secure 误关且与后端契约一致
        monkeypatch.chdir(tmp_path)
        upper_out = tmp_path / "Temp" / "upper-origin"
        with _private_sql_output():
            _prepare_seed(prepare, upper_out, "HTTPS://Admin.Example.Com/")
        app_yaml = yaml.safe_load(
            (upper_out / "application/application.yaml").read_text(encoding="utf-8")
        )
        models = app_yaml["config"]["models"]
        assert models["system"]["refresh_cookie_secure"] is True
        assert models["member_auth"]["refresh_cookie_secure"] is True
        assert models["system"]["allowed_origins"] == [
            "https://admin.example.com",
            "http://tauri.localhost",
            "tauri://localhost",
        ]
        assert models["websocket"]["allowed_origins"] == ["https://admin.example.com"]
        assert ValidationUtils.is_url("https://admin.example.com/favicon.ico")
        DBFileClientConfig(domain="https://admin.example.com")
        mysql_bootstrap = (upper_out / "mysql-init/999_deployment_credentials.sql").read_text(
            encoding="utf-8"
        )
        _check_seed(
            "logo='https://admin.example.com/favicon.ico'" in mysql_bootstrap,
            "mysql",
            "origin-logo",
        )
        _check_seed(
            '{"domain":"https://admin.example.com"}' in mysql_bootstrap, "mysql", "origin-domain"
        )

    @staticmethod
    def test_real_db_test_inserts_supply_all_required_model_columns(converter):
        """核对真库测试中的原始 INSERT 语句完整覆盖当前模型全部非空无默认列。"""
        test_methods = (
            TestSqlDialectSeeds.test_real_mysql_empty_load_bootstrap_once_and_builtin_client_roundtrip,
            TestSqlDialectSeeds.test_real_multidb_empty_load_schema_and_bootstrap_once,
        )
        insert_pattern = re.compile(
            r'INSERT INTO (member_user|member_address)\s*"\s*"\(([^)]+)\)',
            re.DOTALL,
        )
        checked = 0
        for method in test_methods:
            source = inspect.getsource(method)
            for match in insert_pattern.finditer(source):
                table_name = match.group(1)
                raw_cols = match.group(2).replace('"', "").replace("\n", " ")
                inserted_cols = {col.strip() for col in raw_cols.split(",") if col.strip()}
                table = Base.metadata.tables[table_name]
                required_cols = {
                    col.name
                    for col in table.columns
                    if not col.nullable and col.server_default is None and col.computed is None
                }
                missing = required_cols - inserted_cols
                assert not missing, (method.__name__, table_name, missing)
                checked += 1
        assert checked == 8

    @staticmethod
    def test_real_multidb_empty_load_schema_and_bootstrap_once():
        """多方言真库空库装载全部 30 份 SQL，核对 109 表、可空列、排序、生成列与一次性初始化。"""
        if "DUSHAN_BUSINESS_DATABASE_TARGETS" not in os.environ:
            pytest.skip("需要多数据库实例清单 DUSHAN_BUSINESS_DATABASE_TARGETS")

        __tracebackhide__ = True
        prep_mod = _load_docker_prepare_module()
        prepare = prep_mod.Prepare
        targets = load_multidb_targets(os.environ["DUSHAN_BUSINESS_DATABASE_TARGETS"])
        expected_table_names: set[str] = set()
        for mod in TABLE_COUNTS:
            expected_table_names.update(
                _parse_logical_ddl(
                    (
                        TestSqlDialectSeeds.SQL_ROOT / "mysql" / mod / f"00_module_{mod}.sql"
                    ).read_text(encoding="utf-8"),
                    "mysql",
                ).keys()
            )
        assert len(expected_table_names) == 109

        async def _verify_target(target: dict, expected_table_names: set[str]) -> None:
            __tracebackhide__ = True
            from sqlalchemy import event

            from fixtures.resource_ownership import (
                database_marker_sql,
                verify_database_checkout,
                verify_live_database,
            )

            dialect = target["name"]
            db_name = build_isolated_database_name("dialect_init_", dialect=dialect)
            quoted = quote_database_identifier(db_name, dialect=dialect)
            url = make_url(target["url"])
            mysql_like = dialect in {"mysql", "tidb", "oceanbase"}
            pg_like = dialect in {"postgresql", "opengauss", "kingbase"}
            is_dm = dialect == "dm"
            dm_connect_args = {"connection_timeout": 10} if is_dm else {}
            options = (
                {"client_flag": CLIENT.MULTI_STATEMENTS} if mysql_like else dict(dm_connect_args)
            )
            admin_url = (
                url
                if is_dm
                else url.set(
                    database="mysql"
                    if mysql_like
                    else "test"
                    if dialect == "kingbase"
                    else "postgres"
                )
            )
            admin_database = admin_url.username if is_dm else admin_url.database
            target_lock = ExclusiveResourceLock(
                Path(target["lock_dir"]) / f"dialect-init-{dialect}.lock",
                resource_root=Path(target["resource_root"]),
                run_id=target["run_id"],
                purpose=f"dialect_init:{dialect}",
            )
            target_lock.acquire()
            admin_engine = None
            work_engine = None
            tx_engine = None
            created = False
            try:
                admin_engine = create_async_engine(
                    admin_url,
                    isolation_level="AUTOCOMMIT",
                    connect_args=dm_connect_args,
                    hide_parameters=True,
                )
                async with admin_engine.connect() as conn:
                    target_lock.assert_held()
                    await conn.run_sync(verify_live_database, target, database=admin_database)
                    if is_dm:
                        dm_pwd = "Init@" + uuid4().hex
                        await _execute_seed(
                            conn.exec_driver_sql(f'CREATE USER {quoted} IDENTIFIED BY "{dm_pwd}"'),
                            dialect,
                            "create-user",
                        )
                        work_url = url.set(username=db_name, password=dm_pwd, database="")
                    else:
                        suffix = (
                            " CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                            if mysql_like
                            else " DBCOMPATIBILITY 'PG'"
                            if dialect == "opengauss"
                            else ""
                        )
                        await conn.exec_driver_sql(f"CREATE DATABASE {quoted}{suffix}")
                        work_url = url.set(database=db_name)
                    await conn.exec_driver_sql(
                        database_marker_sql(db_name, dialect, target["run_id"])
                    )
                    created = True
                    if is_dm:
                        await conn.exec_driver_sql(f"GRANT RESOURCE TO {quoted}")
                    if not pg_like:
                        expected_table_names = expected_table_names | {"dushan_test_owner"}

                def verify_work_connection(connection):
                    verify_database_checkout(
                        connection, target, database=db_name, owned_name=db_name
                    )

                work_engine = create_async_engine(
                    work_url,
                    isolation_level="AUTOCOMMIT",
                    connect_args=options,
                    hide_parameters=True,
                )
                event.listen(work_engine.sync_engine, "engine_connect", verify_work_connection)
                sql_paths = [
                    TestSqlDialectSeeds.SQL_ROOT / dialect / relative
                    for relative in RELEASE_SQL_FILES
                ]
                assert len(sql_paths) == 30

                async with work_engine.connect() as conn:
                    raw = await conn.get_raw_connection()
                    driver = raw.driver_connection

                    async def execute_script(path):
                        sql_text = path.read_text(encoding="utf-8")
                        if mysql_like:
                            async with driver.cursor() as cur:
                                await cur.execute(sql_text)
                                while await cur.nextset():
                                    pass
                        elif is_dm:
                            for stmt in _split_sql_statements(sql_text):
                                await conn.exec_driver_sql(stmt)
                        else:
                            await driver.execute(sql_text)

                    for path in sql_paths:
                        await execute_script(path)

                    # 升级后重放种子，已保存的运行参数和接口策略版本都必须保留。
                    value_column = '"value"' if is_dm else "value"
                    await conn.exec_driver_sql(
                        f"UPDATE infra_config_data SET {value_column}='11' WHERE id=10900000021003"
                    )
                    await conn.exec_driver_sql(
                        "UPDATE ai_tool_policy SET version=4 WHERE scope_code='admin'"
                    )
                    for path in sql_paths:
                        if path.parent.name == "ai" and not path.name.startswith("00_"):
                            await execute_script(path)
                    steps = await conn.exec_driver_sql(
                        f"SELECT {value_column} FROM infra_config_data WHERE id=10900000021003"
                    )
                    assert steps.scalar_one() == "11"
                    version = await conn.exec_driver_sql("SELECT version FROM ai_tool_policy")
                    assert version.scalar_one() == 4

                    tables = {
                        name.lower()
                        for name in await conn.run_sync(
                            lambda sync: sa_inspect(sync).get_table_names()
                        )
                    }
                    assert tables == expected_table_names, (dialect, tables ^ expected_table_names)

                    # 1. 核对 system_users.{email,mobile,avatar} 可空且无默认值
                    if mysql_like:
                        rows = (
                            await conn.exec_driver_sql(
                                f"SELECT column_name, is_nullable, column_default "
                                f"FROM information_schema.columns "
                                f"WHERE table_schema='{db_name}' AND table_name='system_users' "
                                f"AND column_name IN ('email', 'mobile', 'avatar')"
                            )
                        ).fetchall()
                        _check_seed(len(rows) == 3, dialect, "columns")
                        for col_name, is_nullable, col_default in rows:
                            _check_seed(is_nullable == "YES", dialect, "columns")
                            _check_seed(col_default is None, dialect, "columns")
                        # TiDB/OceanBase/MySQL 核对 utf8mb4_bin 排序规则
                        coll_rows = (
                            await conn.exec_driver_sql(
                                f"SELECT table_name, column_name, collation_name "
                                f"FROM information_schema.columns "
                                f"WHERE table_schema='{db_name}' AND ("
                                f"(table_name='infra_file' AND column_name IN ('storage_path', 'url')) OR "
                                f"(table_name='infra_file_content' AND column_name='path'))"
                            )
                        ).fetchall()
                        _check_seed(len(coll_rows) == 3, dialect, "columns")
                        for _, _, collation in coll_rows:
                            _check_seed(collation == "utf8mb4_bin", dialect, "columns")
                    elif pg_like:
                        rows = (
                            await conn.exec_driver_sql(
                                "SELECT column_name, is_nullable, column_default "
                                "FROM information_schema.columns "
                                "WHERE table_schema = current_schema() "
                                "AND table_name = 'system_users' "
                                "AND column_name IN ('email', 'mobile', 'avatar')"
                            )
                        ).fetchall()
                        _check_seed(len(rows) == 3, dialect, "columns")
                        for col_name, is_nullable, col_default in rows:
                            _check_seed(is_nullable == "YES", dialect, "columns")
                            _check_seed(col_default is None, dialect, "columns")
                    else:
                        rows = (
                            await conn.exec_driver_sql(
                                "SELECT LOWER(COLUMN_NAME), NULLABLE, DATA_DEFAULT "
                                "FROM USER_TAB_COLUMNS "
                                "WHERE TABLE_NAME = 'SYSTEM_USERS' "
                                "AND COLUMN_NAME IN ('EMAIL', 'MOBILE', 'AVATAR')"
                            )
                        ).fetchall()
                        _check_seed(len(rows) == 3, dialect, "columns")
                        for col_name, nullable, col_default in rows:
                            _check_seed(nullable == "Y", dialect, "columns")
                            _check_seed(col_default is None, dialect, "columns")

                    # 2. 核对 member_address 默认地址生成列与软删后复用
                    false_lit = "FALSE" if pg_like else "0"
                    true_lit = "TRUE" if pg_like else "1"
                    now_lit = (
                        "(CURRENT_TIMESTAMP AT TIME ZONE 'UTC')"
                        if pg_like
                        else "GETUTCDATE()"
                        if is_dm
                        else "UTC_TIMESTAMP()"
                    )
                    if is_dm:
                        await conn.exec_driver_sql("SET IDENTITY_INSERT member_user ON")
                    await conn.exec_driver_sql(
                        "INSERT INTO member_user "
                        "(id, mobile, status, register_ip, nickname, avatar, creator, create_time, "
                        "updater, update_time, deleted, point, tag_ids, experience, level_id, "
                        "group_id, credential_revision) VALUES "
                        f"(9001, '13900009001', 1, '127.0.0.1', 'u1', '', 'test', {now_lit}, "
                        f"'test', {now_lit}, {false_lit}, 0, '[]', 0, NULL, NULL, 1)"
                    )
                    if is_dm:
                        await conn.exec_driver_sql("SET IDENTITY_INSERT member_user OFF")
                        await conn.exec_driver_sql("SET IDENTITY_INSERT member_address ON")
                    await conn.exec_driver_sql(
                        "INSERT INTO member_address "
                        "(id, user_id, name, mobile, area_id, detail_address, default_status, "
                        "creator, create_time, updater, update_time, deleted) VALUES "
                        f"(9101, 9001, 'a', '13900009001', 1, 'addr1', {true_lit}, 'test', "
                        f"{now_lit}, 'test', {now_lit}, {false_lit})"
                    )
                    with pytest.raises(SaIntegrityError):
                        await conn.exec_driver_sql(
                            "INSERT INTO member_address "
                            "(id, user_id, name, mobile, area_id, detail_address, default_status, "
                            "creator, create_time, updater, update_time, deleted) VALUES "
                            f"(9102, 9001, 'b', '13900009001', 1, 'addr2', {true_lit}, 'test', "
                            f"{now_lit}, 'test', {now_lit}, {false_lit})"
                        )
                    await conn.exec_driver_sql(
                        f"UPDATE member_address SET deleted={true_lit} WHERE id=9101"
                    )
                    await conn.exec_driver_sql(
                        "INSERT INTO member_address "
                        "(id, user_id, name, mobile, area_id, detail_address, default_status, "
                        "creator, create_time, updater, update_time, deleted) VALUES "
                        f"(9102, 9001, 'b', '13900009001', 1, 'addr2', {true_lit}, 'test', "
                        f"{now_lit}, 'test', {now_lit}, {false_lit})"
                    )
                    if is_dm:
                        await conn.exec_driver_sql("SET IDENTITY_INSERT member_address OFF")

                    # 3. 首次初始化前全部内置用户与客户端均禁用且为哨兵值
                    pre_users = (
                        await conn.exec_driver_sql(
                            "SELECT username, password, status FROM system_users ORDER BY id"
                        )
                    ).fetchall()
                    _check_seed(
                        all(
                            row[1] == prepare.UNINITIALIZED_SENTINEL and row[2] == 0
                            for row in pre_users
                        ),
                        dialect,
                        "inactive-users",
                    )

                # 4. 按部署入口创建非自动提交连接，先验归属，再由部署桥接器开启并核实事务。
                tx_engine = prepare._create_bootstrap_engine(dialect, work_url)
                event.listen(tx_engine.sync_engine, "engine_connect", verify_work_connection)
                admin_hash_1 = bcrypt.hashpw(
                    ("Aa9!" + secrets.token_urlsafe(9)).encode(), bcrypt.gensalt(rounds=12)
                ).decode()
                default_secret_1 = prepare.generate_client_secret()
                member_secret_1 = prepare.generate_client_secret()
                origin_1 = "https://admin.example.com"

                loop = asyncio.get_running_loop()
                async with asyncio.timeout(60), tx_engine.connect() as tx_conn:
                    bridge = prep_mod._AsyncBootstrapConnectionBridge(tx_conn, loop)
                    await asyncio.to_thread(
                        _activate_seed,
                        prepare,
                        bridge,
                        dialect=dialect,
                        admin_password_hash=admin_hash_1,
                        default_client_secret=default_secret_1,
                        member_client_secret=member_secret_1,
                        origin=origin_1,
                    )

                async with work_engine.connect() as conn:
                    first_users = (
                        await conn.exec_driver_sql(
                            "SELECT username, password, status FROM system_users ORDER BY id"
                        )
                    ).fetchall()
                    _check_seed(
                        first_users
                        == [
                            ("admin", admin_hash_1, 1),
                            ("dushan", prepare.UNINITIALIZED_SENTINEL, 0),
                            ("jingli", prepare.UNINITIALIZED_SENTINEL, 0),
                            ("demo", prepare.UNINITIALIZED_SENTINEL, 0),
                        ],
                        dialect,
                        "first-users",
                    )
                    first_clients = (
                        await conn.exec_driver_sql(
                            "SELECT client_id, secret, logo, status "
                            "FROM system_oauth2_client ORDER BY id"
                        )
                    ).fetchall()
                    _check_seed(
                        first_clients
                        == [
                            ("default", default_secret_1, f"{origin_1}/favicon.ico", 1),
                            ("member", member_secret_1, f"{origin_1}/favicon.ico", 1),
                        ],
                        dialect,
                        "first-clients",
                    )
                    first_cfg_raw = (
                        await conn.exec_driver_sql(
                            "SELECT config FROM infra_file_config WHERE id=10300000040001"
                        )
                    ).scalar_one()
                    first_cfg = (
                        first_cfg_raw
                        if isinstance(first_cfg_raw, dict)
                        else json.loads(first_cfg_raw)
                    )
                    _check_seed(first_cfg == {"domain": origin_1}, dialect, "first-config")

                # 5. 二次调用 apply_bootstrap 必须抛受控状态冲突异常（BootstrapPreCommitError）
                admin_hash_2 = bcrypt.hashpw(
                    ("Bb8@" + secrets.token_urlsafe(9)).encode(), bcrypt.gensalt(rounds=12)
                ).decode()
                default_secret_2 = prepare.generate_client_secret()
                member_secret_2 = prepare.generate_client_secret()
                origin_2 = "https://other.example.com"

                async with asyncio.timeout(60), tx_engine.connect() as tx_conn:
                    bridge = prep_mod._AsyncBootstrapConnectionBridge(tx_conn, loop)
                    with pytest.raises(prep_mod.BootstrapError) as second_err:
                        await asyncio.to_thread(
                            prepare.apply_bootstrap,
                            bridge,
                            dialect=dialect,
                            admin_password_hash=admin_hash_2,
                            default_client_secret=default_secret_2,
                            member_client_secret=member_secret_2,
                            origin=origin_2,
                        )
                    _check_bootstrap_conflict(prep_mod, second_err.value, dialect)

                # 6. 非 MySQL 方言拒绝渲染裸激活脚本，且二次拒绝后三张表保持首次激活态零变化
                if dialect != "mysql":
                    with pytest.raises(ValueError, match="mysql"):
                        prepare.render_bootstrap_sql(
                            dialect,
                            admin_password_hash=admin_hash_2,
                            default_client_secret=default_secret_2,
                            member_client_secret=member_secret_2,
                            origin=origin_2,
                        )
                async with work_engine.connect() as conn:
                    second_users = (
                        await conn.exec_driver_sql(
                            "SELECT username, password, status FROM system_users ORDER BY id"
                        )
                    ).fetchall()
                    second_clients = (
                        await conn.exec_driver_sql(
                            "SELECT client_id, secret, logo, status "
                            "FROM system_oauth2_client ORDER BY id"
                        )
                    ).fetchall()
                    second_cfg_raw = (
                        await conn.exec_driver_sql(
                            "SELECT config FROM infra_file_config WHERE id=10300000040001"
                        )
                    ).scalar_one()
                    second_cfg = (
                        second_cfg_raw
                        if isinstance(second_cfg_raw, dict)
                        else json.loads(second_cfg_raw)
                    )
                    _check_seed(second_users == first_users, dialect, "replay-users")
                    _check_seed(second_clients == first_clients, dialect, "replay-clients")
                    _check_seed(second_cfg == first_cfg, dialect, "replay-config")
            finally:
                try:
                    if tx_engine is not None:
                        await tx_engine.dispose()
                finally:
                    try:
                        if work_engine is not None:
                            await work_engine.dispose()
                    finally:
                        try:
                            if created:
                                async with admin_engine.connect() as conn:
                                    target_lock.assert_held()
                                    await conn.run_sync(
                                        verify_live_database,
                                        target,
                                        database=admin_database,
                                        owned_name=db_name,
                                    )
                                    await conn.exec_driver_sql(
                                        f"DROP USER {quoted} CASCADE"
                                        if is_dm
                                        else f"DROP DATABASE {quoted}"
                                    )
                        finally:
                            try:
                                if admin_engine is not None:
                                    await admin_engine.dispose()
                            finally:
                                target_lock.release()

        async def _run_all() -> None:
            __tracebackhide__ = True
            for target in targets:
                await _execute_seed(
                    _verify_target(target, expected_table_names), target["name"], "initialize"
                )

        asyncio.run(_run_all())


@pytest.mark.parametrize(
    "failure", ["stdout", "stderr", "sql", "prepare", "duplicate", "activation", "clients"]
)
def test_bootstrap_failure_keeps_synthetic_values_private(
    tmp_path, monkeypatch, capsys, caplog, failure
):
    from sqlalchemy.exc import StatementError

    prepare = _load_docker_prepare()
    monkeypatch.setattr(sys.modules[__name__], "_load_docker_prepare", lambda: prepare)
    marker = "Aa9!" + secrets.token_hex(30)
    generate = prepare.generate_client_secret
    activate = prepare.apply_bootstrap

    def generate_first():
        if failure == "duplicate":
            return marker
        monkeypatch.setattr(prepare, "generate_client_secret", generate)
        if failure == "prepare":
            print(marker, file=sys.stderr)
            raise RuntimeError(marker)
        if failure == "sql":
            print(f"CREATE PROCEDURE dushan_bootstrap_{marker[4:36]}()")
        if failure in {"stdout", "stderr"}:
            print(marker, file=sys.stdout if failure == "stdout" else sys.stderr)
        return marker

    def apply(connection, **kwargs):
        if failure == "activation":
            statement = f"UPDATE synthetic SET value='{marker}'"
            try:
                raise StatementError(marker, statement, {}, ValueError(), hide_parameters=True)
            except StatementError as exc:
                raise RuntimeError("activation failed") from exc
        result = activate(connection, **kwargs)
        if failure == "clients":
            connection.execute("UPDATE system_oauth2_client SET secret=?", (marker[::-1],))
        return result

    monkeypatch.setattr(prepare, "generate_client_secret", generate_first)
    monkeypatch.setattr(prepare, "apply_bootstrap", apply)
    with pytest.raises(AssertionError) as caught:
        TestSqlDialectSeeds.test_prepare_generates_unique_seven_dialect_bootstrap_and_enforces_one_time_init(
            tmp_path, monkeypatch, capsys
        )
    output = capsys.readouterr()
    report = str(caught.getrepr(style="short")) + caplog.text + output.out + output.err
    if any(
        value in report for value in (marker, marker[::-1], "UPDATE synthetic", "CREATE PROCEDURE")
    ):
        pytest.fail("激活失败诊断包含敏感内容")
    if caught.value.__cause__ is not None or caught.value.__context__ is not None:
        pytest.fail("激活诊断保留了原异常")
    expected = {
        "stdout": "credential-output code=MISMATCH",
        "stderr": "credential-output code=MISMATCH",
        "sql": "script-output code=MISMATCH",
        "prepare": "prepare code=GENERATION_FAILED",
        "duplicate": "prepare code=GENERATION_FAILED",
        "activation": "activate code=BOOTSTRAP_FAILED",
        "clients": "default-client code=MISMATCH",
    }
    assert str(caught.value) == f"mysql step={expected[failure]}"


@pytest.mark.parametrize(
    ("case", "failure"),
    [
        ("rejected", None),
        ("collision", "step=batch-identity"),
        ("cross_call", "step=procedure-call"),
        ("cross_drop", "step=procedure-drop"),
        ("cross_receipt", "step=receipt-write"),
        ("predelete", "step=batch-size"),
        ("create_error", "code=DRIVER_ERROR"),
        ("call_error", "code=DRIVER_ERROR"),
        ("wrong_code", "step=replay-check"),
        ("lost_procedure", "step=replay-procedures"),
        ("lost_receipt", "step=pending-receipt"),
    ],
)
def test_mysql_bootstrap_replay_preserves_pending_batch_and_hides_sql(
    case, failure, caplog, capsys
):
    from unittest.mock import Mock

    prepare = _load_docker_prepare()
    marker = prepare.generate_client_secret()

    def render():
        return prepare.render_bootstrap_sql(
            "mysql",
            admin_password_hash="$2b$12$" + "A" * 21 + "." + "B" * 31,
            default_client_secret=marker,
            member_client_secret=prepare.generate_client_secret(),
            origin="https://site.example",
        )

    script, other_script = render(), render()
    proc, batch = _mysql_bootstrap_batch(script)
    other, pending = _mysql_bootstrap_batch(other_script)
    if case == "collision":
        script = other_script
    elif case == "predelete":
        script = f"DROP PROCEDURE {other};\n" + script
    elif case.startswith("cross_"):
        index = {"cross_call": 2, "cross_drop": 3, "cross_receipt": 4}[case]
        script = script.replace(batch[index], pending[index])

    sent = []

    def execute(statement, *params):
        if not statement.startswith("SELECT "):
            sent.append(statement)
        if case == "create_error" and statement == batch[1]:
            raise pymysql.err.OperationalError(1304, marker + statement)
        if statement == batch[4] or (case == "call_error" and statement == batch[2]):
            print(statement, file=sys.stderr)
            logging.getLogger("sqlalchemy.engine.Engine").warning("%s", statement)
            raise pymysql.err.OperationalError(
                1000 if case == "wrong_code" else 3819, marker + statement
            )

    cursor = Mock(execute=execute)
    existing = ((other, pending[1]),)
    cursor.fetchall.side_effect = [
        existing,
        () if case == "lost_procedure" else existing,
        () if case == "lost_receipt" else ((1,),),
    ]
    cursor.fetchone.return_value = (0,)

    async def replay():
        _check_mysql_replay(cursor, script, other_script)

    diagnostic = ""
    if failure is None:
        asyncio.run(_execute_seed(replay(), "mysql", "roundtrip"))
    else:
        with pytest.raises(AssertionError) as caught:
            asyncio.run(_execute_seed(replay(), "mysql", "roundtrip"))
        diagnostic = str(caught.getrepr(style="short"))
        if caught.value.__cause__ is not None or caught.value.__context__ is not None:
            pytest.fail("重放诊断保留了驱动异常")
        _check_seed(failure in str(caught.value), "mysql", "replay-failure")

    output = capsys.readouterr()
    report = diagnostic + caplog.text + output.out + output.err
    if any(value in report for value in (marker, proc, other, *batch, *pending)):
        pytest.fail("重放诊断包含脚本或调用参数")
    if case in {"collision", "predelete"} or case.startswith("cross_"):
        _check_seed(not sent, "mysql", "replay-preflight")
    else:
        expected = [*pending[:2], f"INSERT INTO {other}_status (committed) VALUES (1)"]
        if case == "create_error":
            expected.extend(batch[:2])
        elif case == "call_error":
            expected.extend(batch[:3])
        else:
            expected.extend(batch[:5])
        _check_seed(sent == expected, "mysql", "replay-order")


def test_unfinished_bootstrap_statement_keeps_script_private():
    marker = uuid4().hex
    with pytest.raises(AssertionError) as caught:
        _split_mysql_delimited_statements(f"UPDATE synthetic SET value='{marker}'")
    if marker in str(caught.getrepr(style="short")):
        pytest.fail("语句解析失败诊断包含脚本")


def test_dialect_user_creation_reports_only_the_failed_step(monkeypatch, tmp_path, caplog, capsys):
    import hashlib
    from functools import partial
    from unittest.mock import MagicMock

    from sqlalchemy.exc import StatementError

    __tracebackhide__ = True
    root = tmp_path / "Temp" / "multidb"
    root.mkdir(parents=True)
    run_id = uuid4().hex
    scope_id = hashlib.sha256(str(root).lower().encode()).hexdigest()[:12]
    target = {
        "tool": "multidb",
        "schema_version": 2,
        "name": "dm",
        "url": "dm://test@localhost/",
        "resource_root": str(root),
        "run_id": run_id,
        "instance_id": "12345",
        "container_id": "container-dm",
        "scope_id": scope_id,
    }
    tracking = {
        "schema_version": 2,
        "resource_root": str(root),
        "scope_id": scope_id,
        "containers": {"dm": {**target, "database": "dm", "initialized": True}},
    }
    for filename, data in (("containers.json", tracking), ("resources.json", [target])):
        staged = root / f"{filename}.tmp"
        staged.write_text(json.dumps(data), encoding="utf-8")
        staged.replace(root / filename)

    monkeypatch.setenv("DUSHAN_BUSINESS_DATABASE_TARGETS", str(root / "resources.json"))
    module = sys.modules[__name__]
    monkeypatch.setattr(
        module, "load_multidb_targets", partial(load_multidb_targets, repo_root=tmp_path)
    )
    engine = MagicMock()
    conn = AsyncMock()
    sync_conn = MagicMock()
    sync_conn.exec_driver_sql.return_value.one.side_effect = [
        (12345, "test"),
        (run_id, "12345", "container-dm", scope_id),
    ]
    conn.run_sync.side_effect = lambda check, *args, **kwargs: check(sync_conn, *args, **kwargs)
    engine.connect.return_value.__aenter__.return_value = conn
    engine.dispose = AsyncMock()
    monkeypatch.setattr(module, "create_async_engine", lambda *args, **kwargs: engine)
    marker = uuid4().hex

    def reject(statement):
        __tracebackhide__ = True
        if sync_conn.exec_driver_sql.return_value.one.call_count != 2:
            pytest.fail("建用户前未核实达梦实例和运行标记")
        logging.getLogger("sqlalchemy.engine.Engine").warning("%s", statement)
        print(statement, file=sys.stderr)
        print(marker)
        raise StatementError(
            marker, statement, {"value": marker}, ValueError(marker), hide_parameters=True
        )

    conn.exec_driver_sql.side_effect = reject
    with pytest.raises(AssertionError) as caught:
        TestSqlDialectSeeds.test_real_multidb_empty_load_schema_and_bootstrap_once()
    assert conn.run_sync.await_count == 1
    assert conn.exec_driver_sql.await_count == 1
    created = re.fullmatch(
        r'CREATE USER "([^"]+)" IDENTIFIED BY "([^"]+)"', conn.exec_driver_sql.await_args.args[0]
    )
    if created is None:
        pytest.fail("未执行建用户语句")
    output = capsys.readouterr()
    report = (
        str(caught.getrepr(style="short", showlocals=True)) + caplog.text + output.out + output.err
    )
    if any(
        value in report for value in (marker, "CREATE USER", "IDENTIFIED BY", *created.groups())
    ):
        pytest.fail("建用户诊断包含驱动输出、语句或参数")
    if caught.value.__cause__ is not None or caught.value.__context__ is not None:
        pytest.fail("建用户诊断保留了原异常")
    assert str(caught.value) == "dm step=create-user code=DRIVER_ERROR"
    engine.dispose.assert_awaited_once()

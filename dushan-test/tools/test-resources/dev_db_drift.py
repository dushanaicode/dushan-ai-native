import argparse
import json
import os
import sys
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pymysql

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "dushan-test"))
from fixtures.release_sql import resolve_release_sql_files  # noqa: E402
from fixtures.resource_ownership import (  # noqa: E402
    ResourceOwnershipError,
    ensure_within_controlled_temp,
    normalize_server_path,
    owned_mysql_database,
    quote_database_identifier,
)

DEV_STATE = REPO / "dushan-backend/Temp/native-dev/state.json"
DEV_RESOURCES = REPO / "dushan-backend/Temp/native-dev/development-resources.json"
TEST_RESOURCES = REPO / "Temp/test-resources/resources.json"
SQL_ROOT = REPO / "dushan-backend/sql/mysql"
REPORT_DIR = REPO / "Temp/test-resources/reports"
DEV_DATABASE = "dushan_native_dev"
AUDIT_COLUMNS = {"create_time", "update_time", "creator", "updater"}
SEED_ID_BATCH_SIZE = 500
COLUMN_ATTRIBUTES: tuple[str, ...] = (
    "column_type",
    "is_nullable",
    "column_default",
    "extra",
    "generation_expression",
    "collation_name",
)


def connect(port: int, password: str, database: str | None = None):
    """建立只读检查用 MySQL 连接，禁用多语句执行。"""
    return pymysql.connect(
        host="127.0.0.1",
        port=port,
        user="root",
        password=password,
        database=database,
        autocommit=True,
        charset="utf8mb4",
        client_flag=0,
    )


def verify_dev_connection(
    connection: Any,
    dev_resources: dict[str, Any],
    dev_database: str,
) -> None:
    """在对比前核验开发库实例实时端口、数据目录（如清单声明）及目标库存在性。"""
    with connection.cursor() as cursor:
        cursor.execute("SELECT @@port, @@datadir")
        row = cursor.fetchone()
    if row is None or len(row) != 2:
        raise ResourceOwnershipError("无法读取开发库 MySQL 实时端口与数据目录")
    live_port, live_datadir_raw = row
    expected_port = int(dev_resources["mysql_port"])
    if int(live_port) != expected_port:
        raise ResourceOwnershipError(f"开发库实时端口与清单不符：{live_port} != {expected_port}")
    if "mysql_datadir" in dev_resources and dev_resources["mysql_datadir"] is not None:
        expected_dir = normalize_server_path(dev_resources["mysql_datadir"])
        live_dir = normalize_server_path(str(live_datadir_raw))
        if live_dir != expected_dir:
            raise ResourceOwnershipError(
                f"开发库实时数据目录与清单不符：{live_dir} != {expected_dir}"
            )
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s",
            (dev_database,),
        )
        if cursor.fetchone() is None:
            raise ResourceOwnershipError(f"开发库不存在目标数据库：{dev_database!r}")


def schema(connection: Any, database: str):
    """读取表、列定义（含生成列表达式与列排序规则）、列顺序与索引快照。"""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT TABLE_NAME FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA=%s AND TABLE_TYPE='BASE TABLE'",
            (database,),
        )
        tables = {row[0] for row in cursor.fetchall()}

        cursor.execute(
            "SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, EXTRA, "
            "GENERATION_EXPRESSION, COLLATION_NAME, ORDINAL_POSITION "
            "FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA=%s "
            "ORDER BY TABLE_NAME, ORDINAL_POSITION",
            (database,),
        )
        columns: dict[tuple[str, str], dict[str, Any]] = {}
        order_lists: dict[str, list[str]] = {}
        for row in cursor.fetchall():
            table_name, col_name = row[0], row[1]
            columns[(table_name, col_name)] = {
                "column_type": row[2],
                "is_nullable": row[3],
                "column_default": row[4],
                "extra": row[5],
                "generation_expression": "" if row[6] is None else row[6],
                "collation_name": row[7],
            }
            order_lists.setdefault(table_name, []).append(col_name)
        orders = {table_name: ",".join(cols) for table_name, cols in order_lists.items()}

        cursor.execute(
            "SELECT TABLE_NAME, INDEX_NAME, NON_UNIQUE, COLUMN_NAME "
            "FROM information_schema.STATISTICS "
            "WHERE TABLE_SCHEMA=%s "
            "ORDER BY TABLE_NAME, INDEX_NAME, SEQ_IN_INDEX",
            (database,),
        )
        index_groups: dict[tuple[str, str], tuple[Any, list[str]]] = {}
        for table_name, index_name, non_unique, col_name in cursor.fetchall():
            key = (table_name, index_name)
            if key not in index_groups:
                index_groups[key] = (non_unique, [])
            index_groups[key][1].append(col_name)
        indexes = {
            key: (non_unique, ",".join(cols)) for key, (non_unique, cols) in index_groups.items()
        }
    return tables, columns, indexes, orders


def _format_column_diff(
    table: str,
    column: str,
    dev_col: dict[str, Any],
    ref_col: dict[str, Any],
) -> str:
    changed_fields = [
        f"{attr}(开发库={dev_col[attr]!r}, 仓库={ref_col[attr]!r})"
        for attr in COLUMN_ATTRIBUTES
        if dev_col[attr] != ref_col[attr]
    ]
    return f"{table}.{column}: " + "; ".join(changed_fields)


def rows_by_id(
    connection: Any,
    database: str,
    table: str,
    *,
    only_ids: Iterable[Any] | None = None,
):
    def column_names():
        if not cursor.description:
            raise ValueError("查询结果缺少列定义")
        return [item[0] for item in cursor.description]

    quoted_db = quote_database_identifier(database, dialect="mysql")
    quoted_table = quote_database_identifier(table, dialect="mysql")
    with connection.cursor() as cursor:
        if only_ids is None:
            cursor.execute(f"SELECT * FROM {quoted_db}.{quoted_table}")
            names = column_names()
            key = names.index("id")
            return names, {row[key]: row for row in cursor.fetchall()}

        id_list = list(only_ids)
        if not id_list:
            cursor.execute(f"SELECT * FROM {quoted_db}.{quoted_table} WHERE 1=0")
            return column_names(), {}

        rows: dict[Any, tuple[Any, ...]] = {}
        for start in range(0, len(id_list), SEED_ID_BATCH_SIZE):
            batch = id_list[start : start + SEED_ID_BATCH_SIZE]
            placeholders = ",".join(["%s"] * len(batch))
            cursor.execute(
                f"SELECT * FROM {quoted_db}.{quoted_table} WHERE `id` IN ({placeholders})",
                tuple(batch),
            )
            if start == 0:
                names = column_names()
                key = names.index("id")
            for row in cursor.fetchall():
                rows[row[key]] = row
        return names, rows


def compare_schema(
    dev: Any,
    reference: Any,
    reference_name: str,
    *,
    dev_database: str = DEV_DATABASE,
    dev_snapshot: tuple[Any, ...] | None = None,
):
    dev_tables, dev_columns, dev_indexes, dev_orders = (
        schema(dev, dev_database) if dev_snapshot is None else dev_snapshot
    )
    ref_tables, ref_columns, ref_indexes, ref_orders = schema(reference, reference_name)
    order_only = sorted(
        t
        for t in dev_tables & ref_tables
        if dev_orders[t] != ref_orders[t]
        and set(dev_orders[t].split(",")) == set(ref_orders[t].split(","))
    )
    return order_only, {
        "缺少的表": sorted(ref_tables - dev_tables),
        "多出的表": sorted(dev_tables - ref_tables),
        "缺少的列": sorted(
            f"{t}.{c}" for t, c in ref_columns.keys() - dev_columns.keys() if t in dev_tables
        ),
        "多出的列": sorted(
            f"{t}.{c}" for t, c in dev_columns.keys() - ref_columns.keys() if t in ref_tables
        ),
        "定义不同的列": sorted(
            _format_column_diff(t, c, dev_columns[(t, c)], ref_columns[(t, c)])
            for t, c in dev_columns.keys() & ref_columns.keys()
            if dev_columns[(t, c)] != ref_columns[(t, c)]
        ),
        "缺少的索引": sorted(
            f"{t}.{i}" for t, i in ref_indexes.keys() - dev_indexes.keys() if t in dev_tables
        ),
        "多出的索引": sorted(
            f"{t}.{i}" for t, i in dev_indexes.keys() - ref_indexes.keys() if t in ref_tables
        ),
        "定义不同的索引": sorted(
            f"{t}.{i}"
            for t, i in dev_indexes.keys() & ref_indexes.keys()
            if dev_indexes[(t, i)] != ref_indexes[(t, i)]
        ),
    }


def compare_seeds(
    dev: Any,
    reference: Any,
    reference_name: str,
    *,
    dev_database: str = DEV_DATABASE,
    dev_tables: set[str] | None = None,
):
    result: dict[str, Any] = {}
    if dev_tables is None:
        with dev.cursor() as cursor:
            cursor.execute(
                "SELECT TABLE_NAME FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA=%s AND TABLE_TYPE='BASE TABLE'",
                (dev_database,),
            )
            dev_tables = {row[0] for row in cursor.fetchall()}
    with reference.cursor() as cursor:
        cursor.execute(
            "SELECT TABLE_NAME FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA=%s AND COLUMN_NAME='id'",
            (reference_name,),
        )
        tables = sorted(row[0] for row in cursor.fetchall())
    for table in tables:
        names, ref_rows = rows_by_id(reference, reference_name, table)
        if not ref_rows:
            continue
        if table not in dev_tables:
            result[table] = {
                "说明": "开发库缺少该表，先处理表结构差异",
                "种子行": len(ref_rows),
            }
            continue
        dev_names, dev_rows = rows_by_id(dev, dev_database, table, only_ids=sorted(ref_rows.keys()))
        if dev_names != names:
            result[table] = {"说明": "列结构不同，先处理表结构差异"}
            continue
        compared = [i for i, name in enumerate(names) if name not in AUDIT_COLUMNS]
        changed = [
            k
            for k in ref_rows.keys() & dev_rows.keys()
            if [ref_rows[k][i] for i in compared] != [dev_rows[k][i] for i in compared]
        ]
        missing = sorted(ref_rows.keys() - dev_rows.keys())
        if changed or missing:
            result[table] = {
                "种子行": len(ref_rows),
                "开发库缺少的种子行": [str(k) for k in missing],
                "内容不同的行": len(changed),
                "不同的列": sorted(
                    {
                        names[i]
                        for k in changed
                        for i in compared
                        if ref_rows[k][i] != dev_rows[k][i]
                    }
                ),
            }
    return result


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="对比本地开发库与全量发布 SQL 的结构及种子漂移")
    parser.add_argument(
        "--test-resources",
        default=None,
        help="测试 MySQL 资源清单路径（默认读取 DUSHAN_SYSTEM_RESOURCES 或 Temp/test-resources/resources.json）",
    )
    parser.add_argument("--dev-resources", default=str(DEV_RESOURCES), help="开发库资源清单路径")
    parser.add_argument("--dev-state", default=str(DEV_STATE), help="开发库状态文件路径")
    parser.add_argument("--dev-database", default=DEV_DATABASE, help="开发库名称")
    parser.add_argument("--sql-root", default=str(SQL_ROOT), help="MySQL 发布 SQL 根目录")
    parser.add_argument(
        "--report-dir", default=str(REPORT_DIR), help="报告输出目录（须位于受控 Temp 下）"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None):
    args = _parse_args(argv)
    if args.test_resources is not None:
        test_resources_value = args.test_resources
    elif "DUSHAN_SYSTEM_RESOURCES" in os.environ:
        test_resources_value = os.environ["DUSHAN_SYSTEM_RESOURCES"]
    else:
        test_resources_value = str(TEST_RESOURCES)

    if not isinstance(args.report_dir, str) or not args.report_dir.strip():
        raise ValueError("参数 --report-dir 显式传入时不能为空")
    report_dir = ensure_within_controlled_temp(
        Path(args.report_dir.strip()), repo_root=REPO, label="漂移报告输出目录"
    )
    dev_resources = json.loads(Path(args.dev_resources).read_text(encoding="utf-8"))
    dev_port = int(dev_resources["mysql_port"])
    dev_password = json.loads(Path(args.dev_state).read_text(encoding="utf-8"))["root_password"]
    sql_files = resolve_release_sql_files(Path(args.sql_root))
    dev = connect(dev_port, dev_password)
    try:
        verify_dev_connection(dev, dev_resources, args.dev_database)
        with owned_mysql_database(
            resource_value=test_resources_value,
            default_prefix="drift_ref_",
            purpose="dev_db_drift",
            repo_root=REPO,
            prefix_env=None,
            sql_files=sql_files,
            include_redis_db=None,
        ) as (_, reference_name, reference):
            dev_snapshot = schema(dev, args.dev_database)
            dev_tables = dev_snapshot[0]
            order_only, structure = compare_schema(
                dev,
                reference,
                reference_name,
                dev_database=args.dev_database,
                dev_snapshot=dev_snapshot,
            )
            report = {
                "时间": datetime.now().isoformat(timespec="seconds"),
                "发布SQL数量": len(sql_files),
                "表结构": structure,
                "仅列顺序不同的表": order_only,
                "种子数据": compare_seeds(
                    dev,
                    reference,
                    reference_name,
                    dev_database=args.dev_database,
                    dev_tables=dev_tables,
                ),
            }
    finally:
        dev.close()
    report_dir.mkdir(parents=True, exist_ok=True)
    output = report_dir / "dev-db-drift.json"
    temporary = output.with_name(f".{output.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    schema_items = sum(len(items) for items in report["表结构"].values())
    print(f"表结构差异：{schema_items} 项（不为 0 时开发库需要升级）")
    for name, items in report["表结构"].items():
        for item in items:
            print(f"  {name}：{item}")
    print(f"仅列顺序不同的表：{report['仅列顺序不同的表']}（不影响使用，不计入升级判断）")
    print(
        f"种子数据不同的表：{len(report['种子数据'])} 个（其中可能包含正常的运行数据变化，需要人工判断）"
    )
    for table, detail in report["种子数据"].items():
        print(f"  {table}：{detail}")
    print(f"完整报告：{output}")
    return 1 if schema_items else 0


if __name__ == "__main__":
    sys.exit(main())

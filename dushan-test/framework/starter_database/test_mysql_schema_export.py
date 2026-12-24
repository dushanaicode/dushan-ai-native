import importlib.util
import os
import re
from pathlib import Path

import pymysql
import pytest

from fixtures.release_sql import RELEASE_SQL_FILES, TABLE_COUNTS, resolve_release_sql_files
from fixtures.resource_ownership import (
    ResourceOwnershipError,
    owned_mysql_database,
    verify_live_mysql,
)

ALL_DIALECTS: tuple[str, ...] = (
    "mysql",
    "postgresql",
    "opengauss",
    "kingbase",
    "tidb",
    "oceanbase",
    "dm",
)


def _load_drift_module(root: Path):
    path = root / "dushan-test/tools/test-resources/dev_db_drift.py"
    spec = importlib.util.spec_from_file_location("_dushan_dev_db_drift", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generated_mysql_schema_and_all_seeds():
    """在专用临时库执行全部 30 份发布 SQL，核对 109 表、生成列表达式、排序规则与种子契约。"""
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL/Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")
    root = Path(__file__).resolve().parents[3]
    sql_files = resolve_release_sql_files(root / "dushan-backend/sql/mysql")
    assert len(sql_files) == 30
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="schema_export_",
        purpose="mysql_schema_export",
        repo_root=root,
        sql_files=sql_files,
        include_redis_db=None,
    ) as (resources, name, connection):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT TABLE_NAME FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA=%s AND TABLE_TYPE='BASE TABLE'",
                (name,),
            )
            tables = [row[0] for row in cursor.fetchall()]
            assert tables.count("dushan_test_owner") == 1
            verify_live_mysql(connection, resources, owned_name=name, work_connection=True)
            tables.remove("dushan_test_owner")
            assert len(tables) == 109, len(tables)
            for module, count in TABLE_COUNTS.items():
                assert sum(t.startswith(f"{module}_") for t in tables) == count
            cursor.execute(
                "SELECT id, assignment_mode, max_concurrent_per_agent, version, dispatch_no "
                "FROM im_config WHERE deleted=0"
            )
            assert cursor.fetchall() == ((10500000020001, "claim", 3, 1, 0),)

            cursor.execute("SELECT COUNT(*) FROM member_config WHERE deleted=0")
            assert cursor.fetchone()[0] == 1

            # 核验生成列表达式与大小写敏感排序规则
            cursor.execute(
                "SELECT TABLE_NAME, COLUMN_NAME, EXTRA, GENERATION_EXPRESSION "
                "FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA=%s AND ("
                "(TABLE_NAME='system_post' AND COLUMN_NAME='active_key') OR "
                "(TABLE_NAME='infra_file_config' AND COLUMN_NAME='master_active') OR "
                "(TABLE_NAME='member_address' AND COLUMN_NAME='default_active_key') OR "
                "(TABLE_NAME='member_user' AND COLUMN_NAME='mobile_active_key') OR "
                "(TABLE_NAME IN ('ai_provider', 'ai_model') AND COLUMN_NAME='active_key') OR "
                "(TABLE_NAME='trade_order_log' AND COLUMN_NAME='event_key') OR "
                "(TABLE_NAME='trade_refund' AND COLUMN_NAME IN ('live_key', 'pay_key')))",
                (name,),
            )
            generated_rows = cursor.fetchall()
            assert len(generated_rows) == 9
            for table_name, col_name, extra, expr in generated_rows:
                assert "GENERATED" in str(extra).upper(), (table_name, col_name, extra)
                assert isinstance(expr, str) and expr.strip(), (table_name, col_name, expr)

            cursor.execute(
                "SELECT TABLE_NAME, COLUMN_NAME, COLLATION_NAME "
                "FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA=%s AND ("
                "(TABLE_NAME='infra_file' AND COLUMN_NAME IN ('storage_path', 'url')) OR "
                "(TABLE_NAME='infra_file_content' AND COLUMN_NAME='path'))",
                (name,),
            )
            collations = cursor.fetchall()
            assert len(collations) == 3
            for table_name, col_name, collation in collations:
                assert collation == "utf8mb4_bin", (table_name, col_name, collation)

            cursor.execute("SELECT COUNT(*) FROM system_dict_type WHERE type='system_menu_type'")
            assert cursor.fetchone()[0] == 0
            cursor.execute(
                "SELECT COUNT(*) FROM system_dict_data WHERE dict_type='system_menu_type'"
            )
            assert cursor.fetchone()[0] == 0
            cursor.execute("SELECT COUNT(*) FROM system_dict_data WHERE tag_style IS NOT NULL")
            assert cursor.fetchone()[0] == 0
            cursor.execute("SELECT COUNT(*) FROM system_dict_data")
            assert cursor.fetchone()[0] > 0
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.columns "
                "WHERE table_schema=%s AND column_name IN "
                "('id','creator','create_time','updater','update_time','deleted') "
                "AND column_comment=''",
                (name,),
            )
            assert cursor.fetchone()[0] == 0
            cursor.execute("SELECT id, code FROM system_post WHERE deleted=0 ORDER BY id LIMIT 1")
            post_id, code = cursor.fetchone()
            cursor.execute("UPDATE system_post SET deleted=1 WHERE id=%s", (post_id,))
            cursor.execute("SELECT active_key FROM system_post WHERE id=%s", (post_id,))
            assert cursor.fetchone()[0] is None
            cursor.execute(
                "INSERT INTO system_post (id,code,name,sort,status,creator,"
                "create_time,updater,update_time,deleted) "
                "SELECT id+100000,code,name,sort,status,creator,create_time,"
                "updater,update_time,0 FROM system_post WHERE id=%s",
                (post_id,),
            )
            cursor.execute(
                "SELECT active_key FROM system_post WHERE code=%s AND deleted=0", (code,)
            )
            assert cursor.fetchone()[0] == 1
            with pytest.raises(pymysql.err.IntegrityError, match="Duplicate entry"):
                cursor.execute("UPDATE system_post SET deleted=0 WHERE id=%s", (post_id,))


def test_schema_export_rejects_invalid_prefix_before_connecting(monkeypatch, tmp_path):
    """经由真实导出校验入口验证：非法数据库名前缀在建立任何 MySQL 连接前直接抛 ValueError。"""
    connect_calls = []

    def record_connect(**kwargs):
        connect_calls.append(kwargs)
        raise AssertionError("非法前缀不得建立数据库连接")

    monkeypatch.setattr(pymysql, "connect", record_connect)
    monkeypatch.setenv(
        "DUSHAN_SYSTEM_RESOURCES", str(tmp_path / "Temp/test-resources/resources.json")
    )
    for bad_prefix in ("", "1invalid_", "bad-name_", "a`b_", "ok;DROP_", "a" * 32):
        monkeypatch.setenv("DUSHAN_TEST_DATABASE_PREFIX", bad_prefix)
        with pytest.raises(ValueError):
            test_generated_mysql_schema_and_all_seeds()
    assert connect_calls == []


def test_seven_dialects_release_sql_manifests_cover_all_tables():
    """离线校验全部七种方言均精确包含 30 份发布 SQL 且建表总数均为 109。"""
    root = Path(__file__).resolve().parents[3]
    drift = _load_drift_module(root)
    mysql_files = drift.resolve_release_sql_files(root / "dushan-backend/sql/mysql")
    assert [
        p.relative_to(root / "dushan-backend/sql/mysql").as_posix() for p in mysql_files
    ] == list(RELEASE_SQL_FILES)
    assert len(mysql_files) == 30
    assert any("crm/00_module_crm.sql" in p.as_posix() for p in mysql_files)
    assert any("im/00_module_im.sql" in p.as_posix() for p in mysql_files)
    assert any("member/00_module_member.sql" in p.as_posix() for p in mysql_files)

    create_table_re = re.compile(
        r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"]?(\w+)[`\"]?", re.I
    )
    for dialect in ALL_DIALECTS:
        dialect_root = root / "dushan-backend/sql" / dialect
        files = drift.resolve_release_sql_files(dialect_root)
        assert len(files) == 30, dialect
        ddl_tables: list[str] = []
        for module in TABLE_COUNTS:
            ddl_path = dialect_root / module / f"00_module_{module}.sql"
            ddl_tables.extend(create_table_re.findall(ddl_path.read_text(encoding="utf-8")))
        unique_tables = {name.lower() for name in ddl_tables}
        assert len(unique_tables) == 109, (dialect, len(unique_tables))
        for module, count in TABLE_COUNTS.items():
            assert sum(t.startswith(f"{module}_") for t in unique_tables) == count, dialect


def test_dev_db_drift_detects_generation_expression_collation_and_missing_member_table(tmp_path):
    """漂移工具必须检出单处生成列表达式变更、单处排序规则变更与缺会员表，且只按种子主键查开发库。"""
    root = Path(__file__).resolve().parents[3]
    drift = _load_drift_module(root)

    # 校验 resolve_release_sql_files 拒绝缺件和多余文件
    incomplete = tmp_path / "incomplete"
    (incomplete / "system").mkdir(parents=True)
    with pytest.raises(FileNotFoundError):
        drift.resolve_release_sql_files(incomplete)

    class FakeDb:
        def __init__(self, tables, columns, indexes, table_rows):
            self.tables = tables
            self.columns = columns
            self.indexes = indexes
            self.table_rows = table_rows
            self.queries: list[tuple[str, tuple]] = []

        def cursor(self):
            return FakeCursor(self)

    class FakeCursor:
        def __init__(self, db: FakeDb):
            self.db = db
            self._rows = []
            self.description = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql: str, params=()):
            self.db.queries.append(
                (sql, tuple(params) if isinstance(params, (list, tuple)) else (params,))
            )
            upper = sql.upper()
            if "FROM INFORMATION_SCHEMA.TABLES" in upper:
                self._rows = [(t,) for t in sorted(self.db.tables)]
            elif "FROM INFORMATION_SCHEMA.COLUMNS" in upper and "COLUMN_NAME='ID'" in upper:
                self._rows = [
                    (t,)
                    for t in sorted(self.db.tables)
                    if any(col[0] == t and col[1] == "id" for col in self.db.columns)
                ]
            elif "FROM INFORMATION_SCHEMA.COLUMNS" in upper:
                self._rows = list(self.db.columns)
            elif "FROM INFORMATION_SCHEMA.STATISTICS" in upper:
                self._rows = list(self.db.indexes)
            elif upper.startswith("SELECT * FROM"):
                match = re.search(r"FROM\s+`[^`]+`\.`([^`]+)`", sql)
                assert match is not None
                table = match.group(1)
                if table not in self.db.table_rows:
                    raise pymysql.err.ProgrammingError(1146, f"Table '{table}' doesn't exist")
                col_names, rows = self.db.table_rows[table]
                self.description = [(name,) for name in col_names]
                if "WHERE `ID` IN" in upper:
                    wanted = set(params)
                    self._rows = [r for r in rows if r[0] in wanted]
                else:
                    self._rows = list(rows)
            else:
                raise AssertionError(f"未预期 SQL：{sql}")

        def fetchall(self):
            return list(self._rows)

    base_tables = {"system_post", "infra_file", "member_config"}
    # (TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, EXTRA, GENERATION_EXPRESSION, COLLATION_NAME, ORDINAL_POSITION)
    base_columns = [
        ("infra_file", "id", "bigint", "NO", None, "auto_increment", "", None, 1),
        ("infra_file", "storage_path", "varchar(512)", "NO", None, "", "", "utf8mb4_bin", 2),
        ("member_config", "id", "bigint", "NO", None, "auto_increment", "", None, 1),
        ("member_config", "point_expire_type", "smallint", "NO", "0", "", "", None, 2),
        ("system_post", "id", "bigint", "NO", None, "auto_increment", "", None, 1),
        (
            "system_post",
            "active_key",
            "tinyint",
            "YES",
            None,
            "STORED GENERATED",
            "(case when (`deleted` = 0) then 1 else NULL end)",
            None,
            2,
        ),
    ]
    base_indexes = [("system_post", "PRIMARY", 0, "id")]
    base_rows = {
        "member_config": (["id", "point_expire_type"], [(10400000020001, 0)]),
        "system_post": (["id", "active_key"], [(1, 1), (999999, 1)]),
    }

    ref_db = FakeDb(
        base_tables,
        base_columns,
        base_indexes,
        {
            "infra_file": (["id", "storage_path"], []),
            "member_config": (["id", "point_expire_type"], [(10400000020001, 0)]),
            "system_post": (["id", "active_key"], [(1, 1)]),
        },
    )

    # 1. 完全一致时零漂移
    same_dev = FakeDb(base_tables, base_columns, base_indexes, base_rows)
    order_only, diff = drift.compare_schema(same_dev, ref_db, "drift_ref_1")
    assert order_only == []
    assert all(len(items) == 0 for items in diff.values()), diff

    # 2. 仅修改一处生成列表达式 -> 必须检出
    gen_columns = [
        (
            *row[:6],
            "(case when (`deleted` = 1) then 1 else NULL end)",
            row[7],
            row[8],
        )
        if row[:2] == ("system_post", "active_key")
        else row
        for row in base_columns
    ]
    gen_dev = FakeDb(base_tables, gen_columns, base_indexes, base_rows)
    _, gen_diff = drift.compare_schema(gen_dev, ref_db, "drift_ref_1")
    assert len(gen_diff["定义不同的列"]) == 1
    assert "system_post.active_key" in gen_diff["定义不同的列"][0]
    assert "generation_expression" in gen_diff["定义不同的列"][0]

    # 3. 仅修改一处列排序规则 -> 必须检出
    coll_columns = [
        (*row[:7], "utf8mb4_unicode_ci", row[8])
        if row[:2] == ("infra_file", "storage_path")
        else row
        for row in base_columns
    ]
    coll_dev = FakeDb(base_tables, coll_columns, base_indexes, base_rows)
    _, coll_diff = drift.compare_schema(coll_dev, ref_db, "drift_ref_1")
    assert len(coll_diff["定义不同的列"]) == 1
    assert "infra_file.storage_path" in coll_diff["定义不同的列"][0]
    assert "collation_name" in coll_diff["定义不同的列"][0]

    # 4. 开发库缺少 member_config 表：结构报缺表，compare_seeds 不崩溃且保留报告，共有表只按主键查询
    missing_member_dev = FakeDb(
        {"system_post", "infra_file"},
        [row for row in base_columns if row[0] != "member_config"],
        base_indexes,
        {"system_post": base_rows["system_post"]},
    )
    _, missing_diff = drift.compare_schema(missing_member_dev, ref_db, "drift_ref_1")
    assert missing_diff["缺少的表"] == ["member_config"]
    seed_diff = drift.compare_seeds(
        missing_member_dev,
        ref_db,
        "drift_ref_1",
        dev_tables={"system_post", "infra_file"},
    )
    assert seed_diff["member_config"]["说明"] == "开发库缺少该表，先处理表结构差异"
    assert seed_diff["member_config"]["种子行"] == 1
    select_queries = [sql for sql, _ in missing_member_dev.queries if sql.startswith("SELECT *")]
    assert len(select_queries) == 1
    assert "WHERE `id` IN (%s)" in select_queries[0]

    # 5. 报告输出目录越出受控 Temp 时直接拒绝（不得写入源码目录或外部目录）
    with pytest.raises(ResourceOwnershipError):
        drift.main(["--report-dir", str(drift.REPO / "dushan-backend/outside-drift-reports")])

    # 6. verify_dev_connection 对非字符串/空串 mysql_datadir 立即报错；compare_schema 可复用快照零重复查询
    class FakeDevCheckCursor:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql: str, params=()):
            self._sql = sql

        def fetchone(self):
            if "SELECT @@PORT" in self._sql.upper():
                return (33181, str(tmp_path / "mysql/data"))
            return ("dushan_ai_native",)

    class FakeDevCheckConn:
        def cursor(self):
            return FakeDevCheckCursor()

    for bad_datadir in (12345, "", "   "):
        with pytest.raises(ResourceOwnershipError, match="服务端目录路径"):
            drift.verify_dev_connection(
                FakeDevCheckConn(),
                {"mysql_port": 33181, "mysql_datadir": bad_datadir},
                "dushan_ai_native",
            )

    reused_dev = FakeDb(base_tables, base_columns, base_indexes, base_rows)
    dev_snapshot = drift.schema(reused_dev, "dushan_ai_native")
    queries_after_snapshot = len(reused_dev.queries)
    order_reused, diff_reused = drift.compare_schema(
        reused_dev,
        ref_db,
        "drift_ref_1",
        dev_database="dushan_ai_native",
        dev_snapshot=dev_snapshot,
    )
    assert order_reused == []
    assert all(len(items) == 0 for items in diff_reused.values())
    assert len(reused_dev.queries) == queries_after_snapshot


def test_dev_db_drift_rejects_empty_or_blank_report_dir_even_inside_controlled_temp(
    monkeypatch, tmp_path
):
    """即便当前工作目录位于受控临时目录内，显式传入空串或纯空白 --report-dir 也必须直接报错。"""
    root = Path(__file__).resolve().parents[3]
    drift = _load_drift_module(root)
    monkeypatch.chdir(tmp_path)
    for bad_dir in ("", "   "):
        with pytest.raises(ValueError, match="参数 --report-dir 显式传入时不能为空"):
            drift.main(["--report-dir", bad_dir])

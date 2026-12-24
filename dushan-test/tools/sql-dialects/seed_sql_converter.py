import argparse
import os
import re
import secrets
from pathlib import Path

from sqlalchemy import Boolean

from framework.starter_database.ddl.ddl_cli import DdlCli
from framework.starter_database.ddl.ddl_dialects import DdlDialects
from framework.starter_database.model.base import Base


class SeedSqlConverter:
    """把 MySQL 空库种子转换为模型对应的方言，不接受未声明的 SQL 语法。"""

    MODULES: tuple[str, ...] = (
        "system",
        "infra",
        "member",
        "crm",
        "im",
        "pay",
        "product",
        "trade",
        "ai",
    )
    EXPECTED_INPUT_SEEDS: tuple[str, ...] = (
        "system/01_system_data.sql",
        "system/02_system_dict_data.sql",
        "system/03_system_menu_data_system.sql",
        "infra/01_infra_data.sql",
        "infra/02_system_menu_data_infra.sql",
        "infra/03_infra_mq_data.sql",
        "member/01_member_data.sql",
        "member/02_system_dict_data_member.sql",
        "member/03_system_menu_data_member.sql",
        "crm/01_bpm_data.sql",
        "crm/02_system_dict_data_bpm.sql",
        "crm/03_system_menu_data_crm.sql",
        "im/01_im_data.sql",
        "im/03_system_menu_data_im.sql",
        "pay/01_pay_data.sql",
        "pay/03_system_menu_data_pay.sql",
        "product/03_system_menu_data_product.sql",
        "trade/01_trade_data.sql",
        "ai/01_ai_data.sql",
        "ai/02_system_dict_data_ai.sql",
        "ai/03_system_menu_data_ai.sql",
    )
    TARGET_DIALECT_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("mysql", ("tidb", "oceanbase")),
        ("postgresql", ("postgresql", "opengauss", "kingbase")),
        ("dm", ("dm",)),
    )
    EXPECTED_INPUT_COUNT: int = 21
    EXPECTED_OUTPUT_COUNT: int = 126

    _TOKEN = re.compile(
        r"\s+|--[^\n]*|/\*.*?\*/|[bB]'[01]+'|'(?:''|\\.|[^'\\])*'"
        r"|`(?:``|[^`])*`|[A-Za-z_][A-Za-z_0-9]*|[+-]?\d+(?:\.\d+)?|[(),;=]",
        re.DOTALL,
    )
    _ESCAPES = {
        "0": "\0",
        "b": "\b",
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "Z": "\x1a",
        "%": "\\%",
        "_": "\\_",
    }

    @staticmethod
    def tokens(source: str) -> list[str]:
        """按 MySQL 字符串规则分词，字符串内的逗号和分号不参与语句分割。"""
        tokens = []
        end = 0
        for match in SeedSqlConverter._TOKEN.finditer(source):
            if match.start() != end:
                raise ValueError(f"不支持的种子 SQL：{source[end : match.start()]!r}")
            token = match.group()
            end = match.end()
            if not token.isspace() and not token.startswith(("--", "/*")):
                tokens.append(token)
        if end != len(source):
            raise ValueError(f"种子 SQL 未完整解析：{source[end:]!r}")
        return tokens

    @staticmethod
    def _string(token: str) -> str:
        """解码 MySQL 的反斜杠和双单引号转义。"""
        return re.sub(
            r"\\(.)|''",
            SeedSqlConverter._unescape,
            token[1:-1],
            flags=re.DOTALL,
        )

    @staticmethod
    def _unescape(match: re.Match) -> str:
        """转换一个 MySQL 转义；未定义的转义按 MySQL 规则去掉反斜杠。"""
        if match.group() == "''":
            return "'"
        return SeedSqlConverter._ESCAPES.get(match[1], match[1])

    @staticmethod
    def _value(tokens: list[str], column, dialect_name: str) -> str:
        """依照真实列类型转换字面量及 UTC 时间表达式。"""
        expression = "".join(tokens)
        if expression.upper() in ("NOW()", "UTC_TIMESTAMP()"):
            if dialect_name == "dm":
                return "GETUTCDATE()"
            return "(CURRENT_TIMESTAMP AT TIME ZONE 'UTC')"
        if len(tokens) != 1:
            raise ValueError(f"不支持的种子表达式：{expression}")
        if expression.upper() == "NULL":
            return "NULL"
        if expression.startswith("'"):
            value = SeedSqlConverter._string(expression)
            if "\0" in value:
                raise ValueError("种子字符串不能包含 NUL")
            return "'" + value.replace("'", "''") + "'"
        if expression.lower().startswith("b'"):
            expression = str(int(expression[2:-1], 2))
        if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", expression):
            raise ValueError(f"不支持的种子表达式：{expression}")
        if isinstance(column.type, Boolean):
            if expression not in ("0", "1"):
                raise ValueError(f"布尔列 {column} 只接受 0 或 1")
            if dialect_name != "dm":
                return "TRUE" if expression == "1" else "FALSE"
        return expression

    @staticmethod
    def _insert(
        tokens: list[str], dialect_name: str, *, only_missing: bool
    ) -> tuple[str, list[str]]:
        """解析当前种子的 INSERT VALUES，并按方言输出一条或多条 INSERT。"""
        index = 1
        if tokens[index].upper() == "IGNORE":
            index += 1
        if tokens[index].upper() != "INTO" or tokens[index + 2] != "(":
            raise ValueError("种子只支持带显式列名的 INSERT INTO")
        table = Base.metadata.tables[tokens[index + 1].strip("`")]
        index += 3
        columns = []
        while tokens[index] != ")":
            columns.append(table.c[tokens[index].strip("`")])
            index += 1
            if tokens[index] == ",":
                index += 1
            elif tokens[index] != ")":
                raise ValueError("种子列名之间必须使用逗号")
        if tokens[index + 1].upper() != "VALUES":
            raise ValueError("种子只支持 INSERT VALUES")
        index += 2
        preparer = DdlDialects.resolve(dialect_name).identifier_preparer
        names = ", ".join(preparer.quote(column.name) for column in columns)
        table_sql = preparer.quote(table.name)
        prefix = f"INSERT INTO {table_sql} ({names})"
        if only_missing:
            id_index = columns.index(table.c.id)
            source = " FROM DUAL" if dialect_name == "dm" else ""
        rows = []
        while index < len(tokens):
            if tokens[index] != "(":
                raise ValueError("种子 VALUES 必须由括号包围")
            index += 1
            row = []
            for column in columns:
                start = index
                depth = 0
                while index < len(tokens):
                    token = tokens[index]
                    if depth == 0 and token in (",", ")"):
                        break
                    depth += (token == "(") - (token == ")")
                    index += 1
                row.append(SeedSqlConverter._value(tokens[start:index], column, dialect_name))
                expected = ")" if len(row) == len(columns) else ","
                if tokens[index] != expected:
                    raise ValueError(f"{table.name} 的种子列数与值数不一致")
                index += 1
            values = ", ".join(row)
            if only_missing:
                if not row[id_index].isdigit():
                    raise ValueError(f"{table.name} 可重放种子必须提供固定整数 ID")
                rows.append(
                    f"{prefix}\nSELECT {values}{source}\n"
                    f"WHERE NOT EXISTS (SELECT 1 FROM {table_sql} WHERE id = {row[id_index]});"
                )
            else:
                rows.append(f"({values})")
            if index < len(tokens):
                if tokens[index] != ",":
                    raise ValueError("种子 VALUES 行之间必须使用逗号")
                index += 1
        if only_missing:
            statements = rows
        elif dialect_name == "dm":
            statements = [f"{prefix} VALUES\n{row};" for row in rows]
        else:
            statements = [prefix + " VALUES\n" + ",\n".join(rows) + ";"]
        if dialect_name == "dm" and any(column.identity is not None for column in columns):
            statements.insert(0, f"SET IDENTITY_INSERT {table_sql} ON;")
            statements.append(f"SET IDENTITY_INSERT {table_sql} OFF;")
        return table.name, statements

    @staticmethod
    def convert(source: str, dialect_name: str, source_name: str) -> str:
        """转换种子文件。AI 增量安装按固定 ID 补缺，其他模块仅供空库装载。"""
        if dialect_name not in ("postgresql", "dm"):
            raise ValueError(f"不支持的种子转换方言：{dialect_name}")
        only_missing = source_name.startswith("mysql/ai/")
        blocks = [
            f"-- 由 {source_name} 生成；请修改 MySQL 源文件后重新生成。",
            "-- 停写后按固定 ID 补充缺失记录，不覆盖已保存的配置。"
            if only_missing
            else "-- 仅用于空库首次初始化，不支持重复执行。",
        ]
        if dialect_name == "postgresql":
            blocks.append("SET standard_conforming_strings = on;")
        statement = []
        seeded_tables = set()
        for token in SeedSqlConverter.tokens(source):
            if token != ";":
                statement.append(token)
                continue
            if statement[0].upper() == "SET":
                if [item.upper() for item in statement] not in (
                    ["SET", "NAMES", "UTF8MB4"],
                    ["SET", "TIME_ZONE", "=", "'+00:00'"],
                ):
                    raise ValueError(f"不支持的会话设置：{statement}")
            elif statement[0].upper() == "INSERT":
                table_name, inserts = SeedSqlConverter._insert(
                    statement, dialect_name, only_missing=only_missing
                )
                seeded_tables.add(table_name)
                blocks.extend(inserts)
            else:
                raise ValueError(f"不支持的种子语句：{statement[0]}")
            statement = []
        if statement:
            raise ValueError("种子语句缺少结尾分号")
        if dialect_name == "postgresql":
            preparer = DdlDialects.resolve(dialect_name).identifier_preparer
            for name in sorted(seeded_tables):
                for column in Base.metadata.tables[name].columns:
                    if column.identity is not None:
                        table_sql = preparer.quote(name)
                        column_sql = preparer.quote(column.name)
                        sequence = f"pg_get_serial_sequence('{table_sql}', '{column.name}')"
                        maximum = f"MAX({column_sql})"
                        if only_missing:
                            # 存量库可能已删除高位记录，重放不应回拨序列。
                            maximum = f"GREATEST({maximum}, nextval({sequence}))"
                        blocks.append(
                            f"SELECT setval({sequence}, {maximum}, true) FROM {table_sql};"
                        )
        return "\n\n".join(blocks) + "\n"

    @staticmethod
    def _resolve_input_seeds(sql_root: Path) -> list[tuple[str, Path]]:
        """校验 MySQL 源目录包含且仅包含约定的种子 SQL。"""
        mysql_root = sql_root / "mysql"
        if not mysql_root.is_dir():
            raise FileNotFoundError(f"缺少 MySQL 种子根目录：{mysql_root}")
        missing = [
            relative
            for relative in SeedSqlConverter.EXPECTED_INPUT_SEEDS
            if not (mysql_root / relative).is_file()
        ]
        if missing:
            raise FileNotFoundError(f"缺少必需的 MySQL 种子输入文件：{missing}")
        empty = [
            relative
            for relative in SeedSqlConverter.EXPECTED_INPUT_SEEDS
            if (mysql_root / relative).stat().st_size == 0
        ]
        if empty:
            raise ValueError(f"MySQL 种子输入文件为空：{empty}")
        allowed_ddl = {f"{module}/00_module_{module}.sql" for module in SeedSqlConverter.MODULES}
        expected_seeds = set(SeedSqlConverter.EXPECTED_INPUT_SEEDS)
        actual_sql = {
            path.relative_to(mysql_root).as_posix()
            for path in mysql_root.rglob("*.sql")
            if path.is_file()
        }
        extra = sorted(actual_sql - expected_seeds - allowed_ddl)
        if extra:
            raise ValueError(f"发现未登记的 MySQL 种子 SQL 文件：{extra}")
        resolved = [
            (relative, mysql_root / relative) for relative in SeedSqlConverter.EXPECTED_INPUT_SEEDS
        ]
        if len(resolved) != SeedSqlConverter.EXPECTED_INPUT_COUNT:
            raise RuntimeError(
                f"MySQL 种子输入数量异常：预期 {SeedSqlConverter.EXPECTED_INPUT_COUNT}，实际 {len(resolved)}"
            )
        return resolved

    @staticmethod
    def generate(sql_root: Path, output_root: Path) -> list[Path]:
        """从 MySQL 种子生成其他六种数据库的文件，先全量转换再写出。"""
        sources = SeedSqlConverter._resolve_input_seeds(sql_root)
        for module in SeedSqlConverter.MODULES:
            DdlCli._import_models(f"module_{module}")

        expected_relative_outputs = {
            f"{dialect}/{relative}"
            for _, targets in SeedSqlConverter.TARGET_DIALECT_GROUPS
            for dialect in targets
            for relative in SeedSqlConverter.EXPECTED_INPUT_SEEDS
        }
        rendered: list[tuple[str, bytes]] = []
        for relative, source in sources:
            original = source.read_bytes()
            source_name = source.relative_to(sql_root).as_posix()
            for dialect_name, targets in SeedSqlConverter.TARGET_DIALECT_GROUPS:
                result = original
                if dialect_name != "mysql":
                    result = SeedSqlConverter.convert(
                        original.decode("utf-8"), dialect_name, source_name
                    ).encode("utf-8")
                if not result:
                    raise ValueError(f"转换后的种子内容为空：{source_name} -> {dialect_name}")
                for dialect in targets:
                    rendered.append((f"{dialect}/{relative}", result))

        rendered_relatives = {item[0] for item in rendered}
        if (
            len(rendered) != SeedSqlConverter.EXPECTED_OUTPUT_COUNT
            or rendered_relatives != expected_relative_outputs
        ):
            raise RuntimeError(
                f"生成种子集合与预期 {SeedSqlConverter.EXPECTED_OUTPUT_COUNT} 份不一致：实际 {len(rendered)} 份"
            )

        outputs: list[Path] = []
        for relative_target, payload in rendered:
            target = output_root / relative_target
            target.parent.mkdir(parents=True, exist_ok=True)
            temp_target = target.parent / f".{target.name}.tmp-{secrets.token_hex(6)}"
            try:
                temp_target.write_bytes(payload)
                os.replace(temp_target, target)
            except BaseException:
                if temp_target.exists():
                    temp_target.unlink()
                raise
            outputs.append(target)

        missing_outputs = [
            path for path in outputs if not path.is_file() or path.stat().st_size == 0
        ]
        if len(outputs) != SeedSqlConverter.EXPECTED_OUTPUT_COUNT or missing_outputs:
            raise RuntimeError(f"种子输出校验失败：缺失或空文件 {missing_outputs}")
        return outputs

    @staticmethod
    def main() -> int:
        """接收 SQL 来源和输出根目录并执行确定性生成。"""
        parser = argparse.ArgumentParser(description="从 MySQL 空库种子生成其他方言")
        parser.add_argument("--sql-root", type=Path, required=True)
        parser.add_argument("--output-root", type=Path, required=True)
        arguments = parser.parse_args()
        outputs = SeedSqlConverter.generate(arguments.sql_root, arguments.output_root)
        if len(outputs) != SeedSqlConverter.EXPECTED_OUTPUT_COUNT:
            raise RuntimeError(
                f"预期生成 {SeedSqlConverter.EXPECTED_OUTPUT_COUNT} 份种子 SQL，实际 {len(outputs)} 份"
            )
        print(f"已生成 {len(outputs)} 份种子 SQL")
        return 0


if __name__ == "__main__":
    raise SystemExit(SeedSqlConverter.main())

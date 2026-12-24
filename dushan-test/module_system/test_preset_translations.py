import runpy
from pathlib import Path

import pytest

from fixtures.config_factory import ConfigFactory
from framework.starter_i18n.config.i18n_options import I18nOptions
from framework.starter_i18n.starter.i18n_starter import I18nStarter


@pytest.mark.unit
@pytest.mark.parametrize(
    "tables",
    [("system_menu",), ("system_dict_type", "system_dict_data")],
    ids=["system_menu", "dictionaries"],
)
def test_mysql_preset_names_match_translations(tables):
    """预置原名必须逐字匹配中文，英文必须存在于所属模块，不能靠语言回退。"""
    tests = Path(__file__).resolve().parents[1]
    backend = tests.parent / "dushan-backend"
    mysql = backend / "sql/mysql"
    # server 包由后端占用，按文件路径复用方言测试的 INSERT 解析器。
    parse_rows = runpy.run_path(str(tests / "server/unit/test_sql_dialect_seeds.py"))[
        "_parse_insert_rows"
    ]
    roots = [
        dict(path=path, scope=path.parents[1].name.removeprefix("module_"), required=True)
        for path in backend.glob("module_*/definitions/i18n")
    ]
    options = ConfigFactory.build(I18nOptions, "i18n", resource_roots=roots)
    bundles = I18nStarter.initialize(options, base_dir=backend).catalog.bundles

    menu_fields = {"group": "path", "page": "component_name", "action": "permission"}
    checked = set()
    errors = []
    for path in sorted(mysql.rglob("*.sql")):
        module = path.relative_to(mysql).parts[0]
        sql = path.read_text(encoding="utf-8")
        for table in tables:
            for row in parse_rows(sql, table):
                if table != "system_menu" and row["creator"] != "system":
                    continue
                checked.add(table)
                if table == "system_menu":
                    kind = row["kind"]
                    key = f"menu.{kind}.{row[menu_fields[kind]]}"
                    name = row["name"]
                elif table == "system_dict_type":
                    key = f"dict_type.{row['type']}"
                    name = row["name"]
                else:
                    key = f"dict_label.{row['dict_type']}.{row['value']}"
                    name = row["label"]
                if not name.strip() or bundles["zh-CN"][module].get(key) != name:
                    errors.append(f"{module} zh-CN {key} 应为 {name!r}")
                english = bundles["en-US"][module].get(key)
                if english is None or not english.strip():
                    errors.append(f"{module} en-US {key} 缺失或为空")

    assert checked == set(tables)
    assert not errors, "\n".join(errors)

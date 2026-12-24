import csv
import re
from pathlib import Path

import pytest
from sqlalchemy import SmallInteger

from module_system.dal.dataobject.announcement.announcement_do import AnnouncementDO
from module_system.definitions.enums.announcement.announcement_visible_scope_enum import (
    AnnouncementVisibleScopeEnum,
)

pytestmark = pytest.mark.unit

DIALECTS = ("mysql", "tidb", "oceanbase", "postgresql", "opengauss", "kingbase", "dm")


def test_announcement_visible_scope_enum_codes_and_labels():
    """公告可见范围枚举编码与文案保持 0-全部、1-仅会员、2-仅管理员。"""
    assert AnnouncementVisibleScopeEnum.ALL.code == 0
    assert AnnouncementVisibleScopeEnum.ALL.label == "全部"
    assert AnnouncementVisibleScopeEnum.MEMBER.code == 1
    assert AnnouncementVisibleScopeEnum.MEMBER.label == "仅会员"
    assert AnnouncementVisibleScopeEnum.ADMIN.code == 2
    assert AnnouncementVisibleScopeEnum.ADMIN.label == "仅管理员"
    assert AnnouncementVisibleScopeEnum.choices() == [
        (0, "全部"),
        (1, "仅会员"),
        (2, "仅管理员"),
    ]


def test_announcement_do_visible_scope_column_and_index():
    """AnnouncementDO 声明非空 visible_scope（默认 2）与状态可见范围组合索引。"""
    table = AnnouncementDO.__table__
    column = table.c["visible_scope"]
    assert isinstance(column.type, SmallInteger)
    assert column.nullable is False
    assert column.default is not None
    assert column.default.arg == AnnouncementVisibleScopeEnum.ADMIN.code

    indexes = {index.name: tuple(col.name for col in index.columns) for index in table.indexes}
    assert indexes["ix_system_announcement_status_scope"] == (
        "status",
        "visible_scope",
    )


def test_announcement_visible_scope_dict_seeds_match_enum_without_duplicate_ids():
    """七库字典种子均包含公告可见范围枚举项且 MySQL 源种子主键无冲突。"""
    sql_root = Path(__file__).resolve().parents[2] / "dushan-backend/sql"
    expected = sorted((str(code), label) for code, label in AnnouncementVisibleScopeEnum.choices())

    for dialect in DIALECTS:
        sql = (sql_root / dialect / "system/02_system_dict_data.sql").read_text(encoding="utf-8")
        assert "'system_announcement_visible_scope'" in sql, dialect
        rows = csv.reader(
            (line for line in sql.splitlines() if line.lstrip().startswith("(")),
            quotechar="'",
            skipinitialspace=True,
        )
        entries = [row[2:5] for row in rows if len(row) >= 5]
        actual = sorted(
            (value, label)
            for label, value, dict_type in entries
            if dict_type == "system_announcement_visible_scope"
        )
        assert actual == expected, dialect

    mysql_sql = (sql_root / "mysql/system/02_system_dict_data.sql").read_text(encoding="utf-8")
    all_ids = [int(match) for match in re.findall(r"\((\d+),", mysql_sql)]
    assert len(all_ids) == len(set(all_ids))

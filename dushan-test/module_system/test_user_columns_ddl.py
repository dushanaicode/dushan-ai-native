import pytest

from framework.starter_database.ddl.ddl_cli import DdlCli
from framework.starter_database.ddl.ddl_exporter import DdlExporter
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO


@pytest.mark.parametrize("dialect", ["mysql", "postgresql"])
def test_must_change_password_has_server_default_false(dialect):
    """种子及直接 SQL 插入省略强制改密标记时，由数据库填入假值。"""
    DdlCli._import_models("module_system")
    table = AdminUserDO.__table__
    column = table.c.must_change_password
    assert column.nullable is False
    assert column.default.arg is False
    assert column.server_default is not None

    ddl = DdlExporter(table.metadata, dialect)._table(table)
    definition = next(
        line.strip()
        for line in ddl.splitlines()
        if line.lstrip().startswith("must_change_password ")
    )
    assert "NOT NULL" in definition
    assert "DEFAULT false" in definition

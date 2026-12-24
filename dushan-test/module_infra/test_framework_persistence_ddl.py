import pytest
from sqlalchemy import MetaData, UniqueConstraint

from framework.starter_database.ddl.ddl_dialects import DdlDialects
from framework.starter_database.ddl.ddl_exporter import DdlExporter
from module_infra.dal.dataobject.mq.mq_outbox_do import MqOutboxDO


@pytest.mark.parametrize("dialect", DdlDialects.names())
def test_outbox_table_compiles_for_supported_databases(dialect):
    """出箱表在七种正式方言下同时编译列、约束、索引和中文注释。"""
    metadata = MetaData()
    table = MqOutboxDO.__table__.to_metadata(metadata)
    assert {
        tuple(key.columns.keys()) for key in table.constraints if isinstance(key, UniqueConstraint)
    } == {("record_id",)}
    assert {tuple(index.columns.keys()) for index in table.indexes} == {
        ("state", "ready_at_us"),
        ("state", "claim_expires_at_us"),
    }
    script = DdlExporter(metadata, dialect).export(title="框架持久能力建表验证")
    assert f"CREATE TABLE {table.name}" in script
    assert table.comment in script
    for column in table.columns:
        assert column.name in script
        assert column.comment
        assert column.comment in script
    for index in table.indexes:
        assert index.name in script
    assert "uk_mq_outbox_record" in script and "UNIQUE" in script
    assert "BIGINT" in script.upper()

from pathlib import Path

import pytest

from module_system.dal.dataobject.notification.notice_message_do import NoticeMessageDO
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO

pytestmark = pytest.mark.unit

DIALECTS = ("mysql", "tidb", "oceanbase", "postgresql", "opengauss", "kingbase", "dm")

EXPECTED_INDEXES = (
    (
        OAuth2AccessTokenDO,
        "ix_system_oauth2_access_token_user",
        ("user_id", "user_type"),
        "CREATE INDEX ix_system_oauth2_access_token_user ON system_oauth2_access_token (user_id, user_type);",
    ),
    (
        OAuth2RefreshTokenDO,
        "ix_system_oauth2_refresh_token_user",
        ("user_id", "user_type"),
        "CREATE INDEX ix_system_oauth2_refresh_token_user ON system_oauth2_refresh_token (user_id, user_type);",
    ),
    (
        NoticeMessageDO,
        "ix_system_notification_message_user_read",
        ("user_id", "user_type", "read_status"),
        "CREATE INDEX ix_system_notification_message_user_read ON system_notification_message (user_id, user_type, read_status);",
    ),
)


@pytest.mark.parametrize(("model", "index_name", "columns", "_ddl"), EXPECTED_INDEXES)
def test_system_models_declare_token_and_notice_message_query_indexes(
    model, index_name: str, columns: tuple[str, ...], _ddl: str
):
    """访问令牌、刷新令牌与站内信模型均声明组合查询索引。"""
    indexes = {
        index.name: tuple(column.name for column in index.columns)
        for index in model.__table__.indexes
    }
    assert indexes.get(index_name) == columns


@pytest.mark.parametrize("dialect", DIALECTS)
def test_all_seven_dialects_system_ddl_include_token_and_notice_message_indexes(dialect: str):
    """七种数据库方言的 system 建表脚本均同步包含三条组合查询索引且保持纯 LF。"""
    sql_path = (
        Path(__file__).resolve().parents[2]
        / "dushan-backend/sql"
        / dialect
        / "system/00_module_system.sql"
    )
    raw = sql_path.read_bytes()
    assert b"\r\n" not in raw, dialect
    content = raw.decode("utf-8")
    for _model, _index_name, _columns, ddl in EXPECTED_INDEXES:
        assert ddl in content, (dialect, ddl)

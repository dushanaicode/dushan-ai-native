"""动态数据源 URL 驱动白名单回归测试（禁止 sqlite/aiosqlite，不影响主库 starter_database）。"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from fixtures.config_factory import ConfigFactory
from framework.common.exception import ConfigurationException, ServiceException
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.public import ConnectionFactory, DataSourceSettings
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from module_infra.controller.admin.data_source.vo.data_source_config_save_req_vo import (
    DataSourceConfigSaveReqVO,
)
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.service.data_source.data_source_config_service_impl import (
    DataSourceConfigServiceImpl,
)
from module_infra.service.data_source.data_source_runtime_service_impl import (
    DataSourceRuntimeServiceImpl,
)
from module_infra.util.data_source.data_source_utils import DataSourceUtils

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "bad_url",
    [
        "sqlite+aiosqlite:///:memory:",
        "sqlite+aiosqlite:///tmp/probe_secret.sqlite",
        "SQLITE+AIOSQLITE:///tmp/probe_secret.sqlite",
        "sqlite:///tmp/probe_secret.sqlite",
        "sqlite+pysqlite:///:memory:",
        "mysql://root:top-secret-pass@127.0.0.1:3306/demo",
        "mysql+pymysql://root:top-secret-pass@127.0.0.1:3306/demo",
        "mysql+unknown_driver://root:top-secret-pass@127.0.0.1:3306/demo",
        "not-a-valid-url",
    ],
)
def test_save_req_vo_rejects_sqlite_and_non_whitelist_drivers(bad_url):
    """后台新建或修改数据源请求模型仅允许白名单内的异步数据库驱动，且报错不回显凭据。"""
    with pytest.raises(ValidationError) as raised:
        DataSourceConfigSaveReqVO(
            name="blocked-source",
            url=bad_url,
            status=1,
            db_type="mysql",
            source_type=1,
        )
    errors = raised.value.errors(include_url=False, include_input=False)
    message = str(errors)
    assert "top-secret-pass" not in message
    assert "probe_secret.sqlite" not in message


@pytest.mark.parametrize(
    ("db_type", "allowed_url"),
    [
        ("mysql", "mysql+aiomysql://user:pass@127.0.0.1:3306/demo"),
        ("tidb", "mysql+aiomysql://user:pass@127.0.0.1:4000/demo"),
        ("postgresql", "postgresql+asyncpg://user:pass@127.0.0.1:5432/demo"),
        ("dm", "dm+dushan_async://user:pass@127.0.0.1:5236/demo"),
        ("opengauss", "opengauss+asyncpg://user:pass@127.0.0.1:5432/demo"),
        ("kingbase", "kingbase+asyncpg://user:pass@127.0.0.1:54321/demo"),
        ("oceanbase", "oceanbase+aiomysql://user:pass@127.0.0.1:2881/demo"),
    ],
)
def test_save_req_vo_accepts_whitelisted_async_drivers(db_type, allowed_url):
    """白名单内受支持的异步数据库驱动与对应类型匹配时均被允许。"""
    vo = DataSourceConfigSaveReqVO(
        name="allowed-source",
        url=allowed_url,
        status=1,
        db_type=db_type,
        source_type=1,
    )
    assert vo.url == allowed_url
    assert vo.db_type == db_type


@pytest.mark.parametrize("bad_db_type", ["", "   ", "sqlite", "oracle", "mssql", "unknown"])
def test_save_req_vo_rejects_unknown_or_unsupported_db_type(bad_db_type):
    """请求解码阶段直接拒绝未知或不在白名单内的数据库类型。"""
    with pytest.raises(ValidationError):
        DataSourceConfigSaveReqVO(
            name="bad-db-type",
            url="mysql+aiomysql://user:pass@127.0.0.1:3306/demo",
            status=1,
            db_type=bad_db_type,
            source_type=1,
        )


@pytest.mark.parametrize(
    ("locale", "status_message", "source_message"),
    [
        ("zh-CN", "修改状态必须是 {values}", "数据源类型必须是 {values}"),
        (
            "en-US",
            "Select Disabled (0) or Enabled (1).",
            "Select Primary (1), Replica (2) or Backup (3).",
        ),
    ],
)
async def test_invalid_enum_messages_preserve_chinese_text_and_show_choices_in_english(
    infra_translator, locale, status_message, source_message
):
    app = FastAPI()
    GlobalExceptionHandler(translator=infra_translator).register(app)

    @app.post("/validate")
    async def validate(request: DataSourceConfigSaveReqVO):
        pytest.fail("不应接受未定义的状态或数据源类型")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/validate",
            json={"name": "test", "status": 2, "dbType": "mysql", "sourceType": 4},
            headers={"Accept-Language": locale},
        )
    assert response.json()["error"]["fields"] == [
        {"field": "status", "message": status_message},
        {"field": "sourceType", "message": source_message},
    ]


def test_save_req_vo_rejects_mismatched_db_type_and_url_driver():
    """数据库类型与连接 URL 驱动不一致时在请求解码阶段直接拒绝。"""
    with pytest.raises(ValidationError) as raised:
        DataSourceConfigSaveReqVO(
            name="mismatch",
            url="postgresql+asyncpg://user:pass@127.0.0.1:5432/demo",
            status=1,
            db_type="mysql",
            source_type=1,
        )
    assert raised.value.errors()[0]["type"] == "validation.infra.data_source.driver_mismatch"


def test_db_type_enum_removes_unused_overlapping_driver_helpers_and_utils_rejects_empty_driver(
    monkeypatch,
):
    """枚举类不再保留重叠驱动与 URL 构造辅助方法；URL 解析缺驱动时直接抛配置异常。"""
    from module_infra.definitions.enums.data_source.data_source_db_type_enum import (
        DataSourceDbTypeEnum,
    )
    from module_infra.util.data_source import data_source_utils as utils_module

    for removed in ("get_driver_info", "get_sqlalchemy_url_scheme", "build_sqlalchemy_url"):
        assert not hasattr(DataSourceDbTypeEnum, removed)

    monkeypatch.setattr(
        utils_module,
        "make_url",
        lambda _url: SimpleNamespace(drivername=None, get_backend_name=lambda: "mysql"),
    )
    with pytest.raises(ConfigurationException) as raised:
        DataSourceUtils.validate_url("mysql+aiomysql://user:pass@127.0.0.1:3306/demo")
    assert raised.value.message_key == "validation.infra.data_source.driver_missing"

    monkeypatch.setattr(
        utils_module,
        "make_url",
        lambda _url: SimpleNamespace(drivername="mysql+aiomysql", get_backend_name=lambda: ""),
    )
    with pytest.raises(ConfigurationException) as raised:
        DataSourceUtils.validate_url("mysql+aiomysql://user:pass@127.0.0.1:3306/demo")
    assert raised.value.message_key == "validation.infra.data_source.dialect_missing"


@pytest.mark.asyncio
async def test_data_source_utils_and_service_block_sqlite_without_creating_file(tmp_path):
    """测试连接、服务层写入口与动态运行时加载均拒绝 sqlite URL，且不创建本地文件。"""
    target_db = tmp_path / "should_not_be_created.sqlite"
    sqlite_url = "sqlite+aiosqlite:///" + target_db.as_posix()
    db_settings = DatabaseSettings.model_validate(
        ConfigFactory.values()["config"]["models"]["database"]
    )

    utility = DataSourceUtils()
    utility.settings = db_settings
    with pytest.raises(ConfigurationException) as raised_util:
        await utility.test_connection(SimpleNamespace(url=sqlite_url))
    assert "should_not_be_created.sqlite" not in raised_util.value.msg
    assert not target_db.exists()

    service = DataSourceConfigServiceImpl()
    service.data_source_utils = utility
    service.data_source_config_mapper = SimpleNamespace(
        select_by_name=AsyncMock(return_value=None),
        select_by_id_for_update=AsyncMock(return_value=SimpleNamespace(id=1, url=sqlite_url)),
        insert=AsyncMock(),
        update_by_id=AsyncMock(),
    )

    bypass_req = SimpleNamespace(
        id=None,
        name="bypass-sqlite",
        url=sqlite_url,
        status=1,
        db_type="sqlite",
        source_type=1,
        is_default=False,
        to_write_dict=lambda **kw: {
            "id": None,
            "name": "bypass-sqlite",
            "url": sqlite_url,
            "status": 1,
            "db_type": "sqlite",
            "source_type": 1,
            "is_default": False,
            "pool_size": 10,
            "max_overflow": 20,
            "pool_recycle": 3600,
            "pool_timeout": 30,
            "echo": False,
            "remark": None,
        },
    )
    with pytest.raises(ServiceException) as raised_svc:
        await DataSourceConfigServiceImpl.create_data_source_config.__wrapped__(service, bypass_req)
    assert raised_svc.value.error_code is ErrorCodeConstants.DATA_SOURCE_CONFIG_TEST_FAILED
    assert not target_db.exists()
    service.data_source_config_mapper.insert.assert_not_awaited()

    unchanged_update = DataSourceConfigSaveReqVO(
        id="1",
        name="legacy-sqlite",
        url=None,
        status=1,
        db_type="mysql",
        source_type=1,
    )
    with pytest.raises(ServiceException) as raised_upd:
        await DataSourceConfigServiceImpl.update_data_source_config.__wrapped__(
            service, unchanged_update
        )
    assert raised_upd.value.error_code is ErrorCodeConstants.DATA_SOURCE_CONFIG_TEST_FAILED
    assert not target_db.exists()
    service.data_source_config_mapper.update_by_id.assert_not_awaited()

    legacy_row = SimpleNamespace(
        id=9,
        url=sqlite_url,
        pool_size=10,
        max_overflow=20,
        pool_timeout=30,
        pool_recycle=3600,
    )
    with pytest.raises(ConfigurationException):
        DataSourceRuntimeServiceImpl._source(legacy_row)
    assert not target_db.exists()


@pytest.mark.asyncio
async def test_framework_starter_database_still_allows_sqlite_for_primary_and_tests():
    """不修改 framework/starter_database：主库配置与测试仍可合法使用 sqlite+aiosqlite。"""
    db_settings = DatabaseSettings.model_validate(
        ConfigFactory.values()["config"]["models"]["database"]
    )
    source = DataSourceSettings(
        name="primary",
        url="sqlite+aiosqlite:///:memory:",
        role="primary",
        weight=100,
        pool=None,
        tls=None,
    )
    async with ConnectionFactory.temporary_engine(source, db_settings) as engine:
        await ConnectionFactory.probe(engine)

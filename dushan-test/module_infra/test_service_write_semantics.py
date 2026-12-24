from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.exceptions import RequestValidationError

from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from module_infra.controller.admin.codegen.vo.codegen_update_req_vo import CodegenUpdateReqVO
from module_infra.controller.admin.config.vo.data.config_data_save_req_vo import (
    ConfigDataSaveReqVO,
)
from module_infra.controller.admin.config.vo.type.config_type_save_req_vo import ConfigTypeSaveReqVO
from module_infra.controller.admin.data_source.vo.data_source_config_save_req_vo import (
    DataSourceConfigSaveReqVO,
)
from module_infra.controller.admin.file.vo.config.file_config_save_req_vo import FileConfigSaveReqVO
from module_infra.dal.dataobject.codegen.codegen_column_do import CodegenColumnDO
from module_infra.dal.dataobject.codegen.codegen_table_do import CodegenTableDO
from module_infra.dal.dataobject.config.infra_config_type_do import InfraConfigTypeDO
from module_infra.dal.dataobject.data_source.data_source_config_do import (
    DataSourceConfigDO,
)
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.service.codegen.codegen_service_impl import CodegenServiceImpl
from module_infra.service.config.config_data_service_impl import ConfigDataServiceImpl
from module_infra.service.config.config_type_service_impl import ConfigTypeServiceImpl
from module_infra.service.data_source.data_source_config_service_impl import (
    DataSourceConfigServiceImpl,
)
from module_infra.service.file.file_config_service_impl import FileConfigServiceImpl

pytestmark = pytest.mark.unit


async def test_required_config_type_returns_entity_and_rejects_absent_type():
    row = InfraConfigTypeDO(id=1, status=StatusEnum.ENABLE.code)
    service = ConfigTypeServiceImpl()
    service.config_type_mapper = SimpleNamespace(select_by_id=AsyncMock(return_value=row))
    assert await service._validate_config_type_exists(1) is row

    service.config_type_mapper.select_by_id.return_value = None
    with pytest.raises(ServiceException):
        await service._validate_config_type_exists(1)
    request = ConfigTypeSaveReqVO(name="配置类型", code="settings", status=StatusEnum.ENABLE.code)
    with pytest.raises(ServiceException):
        await ConfigTypeServiceImpl.update_config_type.__wrapped__(service, request)
    service.config_type_mapper.select_by_id.assert_awaited_with(None)


async def test_create_config_type_writes_module_code():
    service = ConfigTypeServiceImpl()
    service.config_type_mapper = SimpleNamespace(
        select_by_name=AsyncMock(return_value=None),
        select_by_code=AsyncMock(return_value=None),
        insert=AsyncMock(),
    )
    request = ConfigTypeSaveReqVO(name="配置类型", code="settings", module="infra", status=1)
    await service.create_config_type(request)

    written = service.config_type_mapper.insert.await_args.args[0]
    assert written.module == "infra"
    assert type(written.module) is str


async def test_update_config_type_writes_module_code():
    service = ConfigTypeServiceImpl()
    service.config_type_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=InfraConfigTypeDO(id=1, module="system")),
        select_by_name=AsyncMock(return_value=None),
        select_by_code=AsyncMock(return_value=None),
        update_by_id=AsyncMock(),
    )
    after_commit_callbacks = []
    service.config_settings = SimpleNamespace(reload_enabled=True)
    service.database = SimpleNamespace(
        after_commit=lambda cb, name=None: after_commit_callbacks.append((cb, name))
    )
    request = ConfigTypeSaveReqVO(
        id="1", name="配置类型", code="settings", module="infra", status=1
    )
    await ConfigTypeServiceImpl.update_config_type.__wrapped__(service, request)

    written = service.config_type_mapper.update_by_id.await_args.args[0]
    assert written.module == "infra"
    assert type(written.module) is str
    assert len(after_commit_callbacks) == 1


async def test_config_data_type_validation_returns_entity_and_keeps_status_check():
    row = InfraConfigTypeDO(id=1, status=StatusEnum.ENABLE.code)
    service = ConfigDataServiceImpl()
    service.config_type_service = SimpleNamespace(get_config_type_by_id=AsyncMock(return_value=row))
    assert await service._validate_config_type_exists(1) is row
    row.status = StatusEnum.DISABLE.code
    with pytest.raises(ServiceException):
        await service._validate_config_type_exists(1)
    service.config_type_service.get_config_type_by_id.return_value = None
    with pytest.raises(ServiceException):
        await service._validate_config_type_exists(1)


async def test_codegen_patch_preserves_omissions_clears_null_and_protects_schema_fields():
    table = CodegenTableDO(id=1, author="保留作者", remark="旧备注", table_comment="保留描述")
    column = CodegenColumnDO(
        id=2,
        table_id=1,
        column_name="existing_name",
        data_type="varchar",
        order_no=3,
        primary_key=False,
        field_type="str",
        dict_type="old_dictionary",
        example="保留示例",
    )
    service = CodegenServiceImpl()
    service.codegen_table_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=table), update_by_id=AsyncMock()
    )
    service.codegen_column_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=column), update_by_id=AsyncMock()
    )
    request = CodegenUpdateReqVO.model_validate(
        {
            "table": {
                "id": "1",
                "dataSourceConfigId": "7",
                "tableName": "example",
                "className": "Example",
                "remark": None,
                "createTime": "2026-01-01T00:00:00",
            },
            "columns": [
                {
                    "id": "2",
                    "tableId": "1",
                    "columnName": "must_not_replace",
                    "dataType": "bigint",
                    "orderNo": 99,
                    "primaryKey": True,
                    "dictType": None,
                }
            ],
        }
    )
    await CodegenServiceImpl.update_codegen_table.__wrapped__(service, request)
    assert table.author == "保留作者" and table.table_comment == "保留描述"
    assert table.remark is None and table.create_time is None
    assert table.data_source_config_id == 7
    assert column.dict_type is None and column.example == "保留示例"
    assert (column.column_name, column.data_type, column.order_no, column.primary_key) == (
        "existing_name",
        "varchar",
        3,
        False,
    )
    service.codegen_table_mapper.update_by_id.assert_awaited_once_with(table)
    service.codegen_column_mapper.update_by_id.assert_awaited_once_with(column)


@pytest.mark.parametrize("secret", ["omitted", None, "", "******", "[REDACTED]", "new-secret"])
@pytest.mark.parametrize("submit_remark", [False, True])
async def test_file_config_patch_preserves_secrets_and_clears_remark(secret, submit_remark):
    config = {
        "endpoint": "s3.us-east-1.amazonaws.com",
        "bucket": "test-bucket",
        "access_key": "key",
        "access_secret": "old-secret",
        "region": "us-east-1",
        "domain": "https://files.example.test",
        "enable_path_style_access": True,
    }
    old = FileConfigDO(id=1, name="old", storage=20, config=config, remark="旧备注")
    service = FileConfigServiceImpl()
    service.mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=old),
        select_all_for_update=AsyncMock(return_value=[old]),
        update_by_id=AsyncMock(),
    )
    service.files = SimpleNamespace(
        select_count_by_config_id=AsyncMock(return_value=0),
        select_public_count_by_config_id=AsyncMock(return_value=0),
    )
    service.database = SimpleNamespace(after_commit=Mock())
    submitted_config = {
        key: value
        for key, value in config.items()
        if key not in {"access_key", "access_secret", "domain", "enable_path_style_access"}
    }
    if secret != "omitted":
        submitted_config["accessSecret"] = secret
    values = {"id": "1", "name": "new", "storage": 20, "config": submitted_config}
    if submit_remark:
        values["remark"] = None
        submitted_config["domain"] = None
    request = FileConfigSaveReqVO.model_validate(values)
    if secret in (None, ""):
        with pytest.raises(RequestValidationError):
            await FileConfigServiceImpl.update_file_config.__wrapped__(service, request)
        service.mapper.update_by_id.assert_not_awaited()
        service.database.after_commit.assert_not_called()
        return
    await FileConfigServiceImpl.update_file_config.__wrapped__(service, request)
    written = service.mapper.update_by_id.await_args.args[0]
    assert (written.id, written.name, written.storage) == (1, "new", 20)
    assert (vars(old) | vars(written))["remark"] == (None if submit_remark else "旧备注")
    assert written.config["domain"] == (None if submit_remark else config["domain"])
    assert written.config["enable_path_style_access"] is True
    assert written.config["access_key"] == "key"
    if secret == "omitted":
        assert written.config["access_secret"] == "old-secret"
    else:
        assert written.config["access_secret"] == secret
        assert written.config["access_secret"] != "old-secret"
    service.database.after_commit.assert_called_once()


@pytest.mark.parametrize("clear", [False, True])
async def test_config_data_patch_preserves_sort_and_clears_optional_values(clear):
    old = dict(description="旧值", input_type="select", input_props="{}", remark="备注")
    service = ConfigDataServiceImpl()
    service.config_data_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=SimpleNamespace(id=1, sort=9, **old)),
        select_by_key=AsyncMock(return_value=None),
        update_by_id=AsyncMock(),
    )
    service._validate_config_type_exists = AsyncMock()
    service._schedule_refresh = AsyncMock()
    changes = dict.fromkeys(old) if clear else {}
    request = ConfigDataSaveReqVO(
        id="1",
        type_id="2",
        name="配置",
        key="app.name",
        value="新值",
        visible=False,
        **changes,
    )
    await ConfigDataServiceImpl.update_config.__wrapped__(service, request)
    written = vars(service.config_data_mapper.update_by_id.await_args.args[0])
    assert "sort" not in written
    assert (old | written).items() >= (old | changes).items()
    service._schedule_refresh.assert_awaited_once()


@pytest.mark.parametrize("clear", [False, True])
async def test_config_type_patch_preserves_module(clear):
    old = InfraConfigTypeDO(id=1, module="infra", remark="备注")
    service = ConfigTypeServiceImpl()
    service.config_type_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=old),
        select_by_name=AsyncMock(return_value=None),
        select_by_code=AsyncMock(return_value=None),
        update_by_id=AsyncMock(),
    )
    service._schedule_refresh = AsyncMock()
    request = ConfigTypeSaveReqVO(
        id="1",
        name="分类",
        code="settings",
        status=1,
        **({"remark": None} if clear else {}),
    )
    await ConfigTypeServiceImpl.update_config_type.__wrapped__(service, request)
    after = vars(old) | vars(service.config_type_mapper.update_by_id.await_args.args[0])
    assert after["module"] == "infra"
    assert after["remark"] == (None if clear else "备注")


@pytest.mark.parametrize("clear", [False, True])
async def test_data_source_patch_retains_url_default_and_pool(clear):
    old = DataSourceConfigDO(
        id=1,
        url="mysql+aiomysql://example.test/db",
        status=0 if clear else 1,
        source_type=1,
        is_default=not clear,
        pool_size=23,
        max_overflow=0,
        pool_recycle=90,
        pool_timeout=12,
        echo=True,
        remark="备注",
    )
    service = DataSourceConfigServiceImpl()
    service.data_source_config_mapper = SimpleNamespace(
        select_by_id_for_update=AsyncMock(return_value=old),
        select_list_by_source_type_for_update=AsyncMock(),
        select_by_name=AsyncMock(return_value=None),
        update_by_id=AsyncMock(),
    )
    service._reload_datasources = AsyncMock()
    service._require_connection = AsyncMock()
    request = DataSourceConfigSaveReqVO(
        id="1",
        name="配置",
        db_type="mysql",
        source_type=1,
        status=1,
        **({"remark": None, "url": None} if clear else {}),
    )
    await DataSourceConfigServiceImpl.update_data_source_config.__wrapped__(service, request)
    service.data_source_config_mapper.select_list_by_source_type_for_update.assert_not_awaited()
    after = vars(old) | vars(service.data_source_config_mapper.update_by_id.await_args.args[0])
    if clear:
        probe = service._require_connection.await_args.args[0]
        assert probe.status == 1
        assert probe.pool_size == 23
        assert probe.url == old.url
    for field in (
        "url",
        "is_default",
        "pool_size",
        "max_overflow",
        "pool_recycle",
        "pool_timeout",
        "echo",
    ):
        assert after[field] == getattr(old, field)
    assert after["remark"] == (None if clear else "备注")

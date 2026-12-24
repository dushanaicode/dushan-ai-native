"""数据源连接测试失败原因词条回归测试。"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from framework.common.exception import ConfigurationException, ServiceException
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException
from module_infra.controller.admin.data_source.vo.data_source_config_save_req_vo import (
    DataSourceConfigSaveReqVO,
)
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.service.data_source.data_source_config_service_impl import (
    DataSourceConfigServiceImpl,
)

pytestmark = pytest.mark.unit


def _make_validation_error() -> ValidationError:
    try:
        DataSourceConfigSaveReqVO.model_validate({})
    except ValidationError as error:
        return error
    raise AssertionError("预期触发 Pydantic ValidationError")


def _make_service() -> DataSourceConfigServiceImpl:
    service = DataSourceConfigServiceImpl()
    service.data_source_utils = SimpleNamespace(test_connection=AsyncMock())
    service.data_source_config_mapper = SimpleNamespace(select_by_id=AsyncMock())
    return service


def test_validate_url_driver_failure_returns_chinese_reason_without_class_name():
    """驱动白名单或连接 URL 校验失败时返回中文原因，不含异常类名。"""
    with pytest.raises(ServiceException) as raised:
        DataSourceConfigServiceImpl._validate_url_driver("sqlite+aiosqlite:///:memory:")

    assert raised.value.error_code is ErrorCodeConstants.DATA_SOURCE_CONFIG_TEST_FAILED
    assert raised.value.message_key == "infra.data_source.test_driver_unsupported"
    assert "ConfigurationException" not in raised.value.msg


@pytest.mark.parametrize(
    "error",
    [
        ConfigurationException(msg="private-secret"),
        _make_validation_error(),
    ],
)
async def test_require_connection_config_and_validation_errors_return_chinese_reason(error):
    """配置或校验异常返回“连接配置不正确”，不含异常类名与原始凭据。"""
    service = _make_service()
    service.data_source_utils.test_connection.side_effect = error

    with pytest.raises(ServiceException) as raised:
        await service._require_connection(object())

    assert raised.value.error_code is ErrorCodeConstants.DATA_SOURCE_CONFIG_TEST_FAILED
    assert raised.value.message_key == "infra.data_source.test_config_invalid"
    assert type(error).__name__ not in raised.value.msg
    assert "private-secret" not in raised.value.msg
    assert raised.value.__cause__ is error


@pytest.mark.parametrize(
    "error",
    [
        DatabaseException(error_code=DatabaseErrorCodes.ERROR),
        DatabaseException(error_code=DatabaseErrorCodes.CONNECTION_FAILED),
        DatabaseException(error_code=DatabaseErrorCodes.POOL_TIMEOUT),
        DatabaseException(error_code=DatabaseErrorCodes.STATEMENT_TIMEOUT),
        ConnectionRefusedError("127.0.0.1:19999 private-secret"),
        TimeoutError("private-secret"),
    ],
)
async def test_require_connection_database_and_os_errors_return_chinese_reason(error):
    """数据库连接与网络异常返回中文连接排查提示，不含异常类名与原始凭据。"""
    service = _make_service()
    service.data_source_utils.test_connection.side_effect = error

    with pytest.raises(ServiceException) as raised:
        await service._require_connection(object())

    assert raised.value.error_code is ErrorCodeConstants.DATA_SOURCE_CONFIG_TEST_FAILED
    assert raised.value.message_key == "infra.data_source.test_unreachable"
    assert type(error).__name__ not in raised.value.msg
    assert "private-secret" not in raised.value.msg
    assert raised.value.__cause__ is error


async def test_require_connection_other_database_exception_propagates_unchanged():
    """非连接类 DatabaseException 仍照原样抛出。"""
    service = _make_service()
    error = DatabaseException(error_code=DatabaseErrorCodes.PROGRAMMING_ERROR)
    service.data_source_utils.test_connection.side_effect = error

    with pytest.raises(DatabaseException) as raised:
        await service._require_connection(object())

    assert raised.value is error

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.common.exception import ServiceException
from framework.common.schemas.request import IdReqVO
from module_infra.controller.admin.config.config_data_controller import ConfigDataController
from module_infra.controller.admin.data_source.data_source_config_controller import (
    DataSourceConfigController,
)
from module_infra.controller.admin.file.file_config_controller import FileConfigController
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants

pytestmark = pytest.mark.unit


async def test_get_missing_file_config_raises_not_exists():
    """查询不存在的文件配置时返回明确业务错误码。"""
    service = SimpleNamespace(get_file_config=AsyncMock(return_value=None))

    with pytest.raises(ServiceException) as error:
        await FileConfigController.get_file_config(IdReqVO(id="10"), service)

    assert error.value.error_code == ErrorCodeConstants.FILE_CONFIG_DATA_NOT_EXISTS


async def test_get_missing_data_source_config_raises_not_exists():
    """查询不存在的数据源配置时返回明确业务错误码。"""
    service = SimpleNamespace(get_data_source_config=AsyncMock(return_value=None))

    with pytest.raises(ServiceException) as error:
        await DataSourceConfigController.get_data_source_config(IdReqVO(id="10"), service)

    assert error.value.error_code == ErrorCodeConstants.DATA_SOURCE_CONFIG_DATA_NOT_EXISTS


async def test_get_missing_config_data_raises_not_exists():
    """查询不存在的参数配置数据时返回明确业务错误码。"""
    service = SimpleNamespace(get_config_with_type_name=AsyncMock(return_value=None))

    with pytest.raises(ServiceException) as error:
        await ConfigDataController.get_config(IdReqVO(id="10"), service)

    assert error.value.error_code == ErrorCodeConstants.CONFIG_DATA_NOT_EXISTS

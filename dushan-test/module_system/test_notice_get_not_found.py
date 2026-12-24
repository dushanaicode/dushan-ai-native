from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.common.exception import ServiceException
from framework.common.schemas.request import IdReqVO
from module_system.controller.admin.notification.notice_controller import NoticeController
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants

pytestmark = pytest.mark.unit


@pytest.mark.asyncio
async def test_get_missing_notice_raises_notice_not_found():
    service = SimpleNamespace(get_notice=AsyncMock(return_value=None))

    with pytest.raises(ServiceException) as error:
        await NoticeController.get_notice(IdReqVO(id="10"), service)

    assert error.value.error_code == ErrorCodeConstants.NOTICE_NOT_FOUND

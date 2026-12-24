from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import inspect

from framework.common.exception import ServiceException
from module_infra.controller.admin.mq.vo.mq.mq_save_req_vo import MqSaveReqVO
from module_infra.dal.dataobject.mq.mq_do import MqDO
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.service.mq.mq_definition_service_impl import MqDefinitionServiceImpl

pytestmark = pytest.mark.unit


def _make_mq_service(existing: MqDO | None):
    declaration = SimpleNamespace(
        key="infra.mail.send",
        destination="infra_mail_send",
        retry=SimpleNamespace(count=3),
    )
    service = MqDefinitionServiceImpl()
    service.mq = SimpleNamespace(declarations=[declaration])
    service.mq_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=existing),
        select_by_topic=AsyncMock(return_value=existing),
        select_by_consumer=AsyncMock(return_value=existing),
        update_by_id=AsyncMock(),
    )
    return service


@pytest.mark.parametrize("record_id", [None, "10"])
async def test_update_missing_mq_definition_raises_not_exists(record_id):
    """更新不存在的消息队列定义时先返回 MQ_DEFINITION_NOT_EXISTS，不执行更新。"""
    service = _make_mq_service(existing=None)
    payload = {
        "topic": "infra_mail_send",
        "consumer": "infra.mail.send",
        "retryCount": 3,
        "description": "新描述",
    }
    if record_id is not None:
        payload["id"] = record_id
    request = MqSaveReqVO.model_validate(payload)

    with pytest.raises(ServiceException) as error:
        await service.update_mq_definition(request)

    assert error.value.error_code == ErrorCodeConstants.MQ_DEFINITION_NOT_EXISTS
    service.mq_mapper.update_by_id.assert_not_awaited()


async def test_update_mq_definition_preserves_unsubmitted_runtime_overrides():
    """客户端未提交 enabled/concurrency/prefetch 时，更新不覆写已有部署覆盖参数。"""
    existing = MqDO(
        id=10,
        topic="infra_mail_send",
        consumer="infra.mail.send",
        retry_count=3,
        description="旧描述",
        enabled=False,
        concurrency=4,
        prefetch=16,
    )
    service = _make_mq_service(existing=existing)
    request = MqSaveReqVO.model_validate(
        {
            "id": "10",
            "topic": "infra_mail_send",
            "consumer": "infra.mail.send",
            "retryCount": 3,
            "description": "仅改描述",
        }
    )

    await service.update_mq_definition(request)

    service.mq_mapper.update_by_id.assert_awaited_once()
    written = service.mq_mapper.update_by_id.await_args.args[0]
    written_columns = set(inspect(written).dict) - {"_sa_instance_state"}
    assert written_columns == {"id", "topic", "consumer", "retry_count", "description"}
    assert written.description == "仅改描述"
    assert "enabled" not in written_columns
    assert "concurrency" not in written_columns
    assert "prefetch" not in written_columns


async def test_update_mq_definition_writes_explicitly_submitted_overrides():
    """客户端显式提交 enabled/concurrency/prefetch（含显式置空）时正常写入。"""
    existing = MqDO(
        id=10,
        topic="infra_mail_send",
        consumer="infra.mail.send",
        retry_count=3,
        enabled=True,
        concurrency=4,
        prefetch=16,
    )
    service = _make_mq_service(existing=existing)
    request = MqSaveReqVO.model_validate(
        {
            "id": "10",
            "topic": "infra_mail_send",
            "consumer": "infra.mail.send",
            "retryCount": 3,
            "enabled": False,
            "concurrency": 8,
            "prefetch": None,
        }
    )

    await service.update_mq_definition(request)

    written = service.mq_mapper.update_by_id.await_args.args[0]
    written_dict = {k: v for k, v in inspect(written).dict.items() if k != "_sa_instance_state"}
    assert written_dict["enabled"] is False
    assert written_dict["concurrency"] == 8
    assert "prefetch" in written_dict and written_dict["prefetch"] is None

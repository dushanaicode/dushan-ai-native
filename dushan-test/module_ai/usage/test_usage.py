from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from framework.common.page import PageResult
from module_ai.controller.admin.usage.usage_controller import UsageController
from module_ai.controller.admin.usage.vo.usage_filter_req_vo import UsageFilterReqVO
from module_ai.controller.admin.usage.vo.usage_query_req_vo import UsageQueryReqVO
from module_ai.controller.admin.usage.vo.usage_record_vo import UsageRecordVO
from module_ai.controller.admin.usage.vo.usage_resp_vo import UsageRespVO
from module_ai.service.usage.usage_service_impl import UsageServiceImpl
from module_system.api.user.admin_user_api import AdminUserApi

WINDOW = {"startTime": "2026-12-21T18:00:00", "endTime": "2026-12-22T18:00:00"}


@pytest.mark.parametrize(
    "extra",
    [
        {"startTime": "2026-12-22T18:00:00"},
        {"endTime": "2026-12-21T17:00:00"},
        {"startTime": "2026-12-21T18:00:00Z"},
        {"endTime": "2026-12-22T18:00:00.450"},
        {"startTime": "2026-12-21"},
        {"userId": "001"},
        {"modelId": 55},
        {"page": 1},
    ],
)
def test_filter_rejects_ambiguous_values(extra):
    with pytest.raises(ValidationError):
        UsageFilterReqVO.model_validate({**WINDOW, **extra})


def test_pagination_and_ids():
    payload = dict(WINDOW, modelId="34", userId="98", page=1, pageSize=100)
    query = UsageQueryReqVO.model_validate(payload)
    assert (query.user_id, query.model_id) == (98, 34)
    assert query.start_time.tzinfo is None
    with pytest.raises(ValidationError):
        UsageQueryReqVO.model_validate(dict(payload, pageSize=101))
    with pytest.raises(ValidationError):
        UsageQueryReqVO.model_validate(WINDOW)


def record():
    return UsageRecordVO(
        id=1,
        conversation_id=2,
        user_id=3,
        model_id=4,
        provider_id=5,
        request_id="a" * 32,
        step=1,
        create_time="2026-12-22T17:00:00.123456",
        elapsed_ms=0,
        state="cancelled",
        meter="unknown",
        input_tokens=None,
        output_tokens=None,
        error_code=None,
    )


def test_null_counts_and_zero():
    item = UsageRespVO(
        **record().model_dump(), error_text=None, user_name=None, model_name="推理模型"
    ).to_response()
    assert item["userName"] is None and item["modelName"] == "推理模型"
    assert item["inputTokens"] is None and item["outputTokens"] is None
    assert item["elapsedMs"] == 0 and item["createTime"] == "2026-12-22T17:00:00"
    assert item["userId"] == "3" and item["conversationId"] == "2"


async def test_usage_page_batches_names_and_retains_deleted_staff(error_texts):
    req = UsageQueryReqVO(**WINDOW, page=1, pageSize=10)
    first = record().model_copy(update={"error_code": 1022014, "state": "failed"})
    second = first.model_copy(update={"id": "2", "model_id": "5", "user_id": "6"})
    service = UsageServiceImpl()
    service.page = AsyncMock(return_value=PageResult[UsageRecordVO](items=[first, second], total=2))
    service.usage = AsyncMock()
    models = Mock()
    models.all.return_value = [(4, "推理模型"), (5, "通用模型")]
    service.usage.read_from_primary.return_value = models
    users = AsyncMock(spec=AdminUserApi)
    users.get_user_map.return_value = {3: SimpleNamespace(nickname="渡山")}
    result = await UsageController.page(req, service, users, error_texts)
    assert [(r.user_name, r.model_name) for r in result.data.items] == [
        ("渡山", "推理模型"),
        (None, "通用模型"),
    ]
    assert "密钥" in result.data.items[0].to_response()["errorText"]
    users.get_user_map.assert_awaited_once_with({3, 6})
    service.usage.read_from_primary.assert_awaited_once()
    stmt = service.usage.read_from_primary.await_args.args[0]
    assert set(stmt.compile().params["id_1"]) == {4, 5}

    models.all.return_value = [(4, "推理模型")]
    with pytest.raises(KeyError, match="5"):
        await UsageController.page(req, service, users, error_texts)
    service.page.return_value = PageResult[UsageRecordVO].empty(2)
    service.usage.reset_mock()
    users.reset_mock()
    empty = await UsageController.page(req, service, users, error_texts)
    assert empty.data.items == [] and empty.data.total == 2
    users.get_user_map.assert_not_awaited()
    service.usage.read_from_primary.assert_not_awaited()

from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from framework.common.enums import ApplicationEnvironmentEnum, StatusEnum
from module_system.controller.admin.sms.vo.channel.sms_channel_save_req_vo import (
    SmsChannelSaveReqVO,
)
from module_system.dal.dataobject.sms.sms_channel_do import SmsChannelDO
from module_system.service.sms.sms_channel_service_impl import SmsChannelServiceImpl

pytestmark = pytest.mark.unit


def _base_create_payload(**overrides):
    payload = {
        "signature": "渡山测试",
        "code": "DEBUG_DING_TALK",
        "status": StatusEnum.ENABLE.code,
        "apiKey": "test-api-key",
        "apiSecret": "test-api-secret",
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize(
    ("secret_override", "expected_loc"),
    [
        ({"omit": True}, ("api_secret",)),
        ({"value": None}, ("apiSecret",)),
        ({"value": ""}, ("apiSecret",)),
    ],
)
def test_sms_channel_create_rejects_missing_or_empty_api_secret(secret_override, expected_loc):
    """新增短信渠道缺少或留空 API 密钥时被拒绝，并返回中文提示。"""
    payload = _base_create_payload()
    if secret_override.get("omit"):
        payload.pop("apiSecret")
    else:
        payload["apiSecret"] = secret_override["value"]

    with pytest.raises(ValidationError) as exc_info:
        SmsChannelSaveReqVO.model_validate(payload)
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == expected_loc
    assert errors[0]["type"] == "validation.system.sms_api_secret_required"
    assert "短信 API 的密钥不能为空" in errors[0]["msg"]


def test_sms_channel_create_accepts_non_empty_api_secret():
    """新增短信渠道提供非空 API 密钥时校验通过。"""
    vo = SmsChannelSaveReqVO.model_validate(_base_create_payload())
    assert vo.api_secret == "test-api-secret"


@pytest.mark.parametrize("secret_fields", [{}, {"apiSecret": None}])
async def test_sms_channel_update_omitting_or_null_api_secret_preserves_existing_value(
    secret_fields,
):
    """修改短信渠道时省略或传 null 的 API 密钥通过校验，并保留数据库原值。"""
    payload = {
        "id": "42",
        "signature": "渡山测试",
        "code": "DEBUG_DING_TALK",
        "status": StatusEnum.ENABLE.code,
        **secret_fields,
    }
    request = SmsChannelSaveReqVO.model_validate(payload)
    service = SmsChannelServiceImpl()
    service.environment = ApplicationEnvironmentEnum.DEVELOPMENT
    service.sms_channel_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=SmsChannelDO(id=42, code="DEBUG_DING_TALK")),
        update_by_id=AsyncMock(),
    )
    service.sms_template_mapper = SimpleNamespace(
        exists_verification_template_by_channel_id=AsyncMock(return_value=False),
    )

    await unwrap(service.update_sms_channel)(service, request)

    written = service.sms_channel_mapper.update_by_id.await_args.args[0]
    assert "api_secret" not in vars(written)


def test_sms_channel_update_rejects_empty_string_api_secret():
    """修改短信渠道时显式传入空字符串密钥被拒绝。"""
    with pytest.raises(ValidationError) as exc_info:
        SmsChannelSaveReqVO.model_validate(
            {
                "id": "42",
                "signature": "渡山测试",
                "code": "DEBUG_DING_TALK",
                "status": StatusEnum.ENABLE.code,
                "apiSecret": "",
            }
        )
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("apiSecret",)
    assert "短信 API 的密钥不能为空" in errors[0]["msg"]

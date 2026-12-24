from types import SimpleNamespace
from typing import get_type_hints
from unittest.mock import AsyncMock

import pytest

from framework.common.exception import ServiceException
from framework.starter_auth.core.auth_provider_registry import AuthProviderRegistry
from framework.starter_auth.public import (
    AuthErrorCodes,
    AuthException,
)
from framework.starter_web.public import (
    RequestContext,
)
from module_system.api.social.dto.social_user_resp_dto import SocialUserRespDTO
from module_system.api.social.social_user_api import SocialUserApi
from module_system.api.social.social_user_api_impl import SocialUserApiImpl
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum
from module_system.framework.social.model.social_auth_config import SocialAuthConfig
from module_system.service.social.social_client_service_impl import SocialClientServiceImpl
from module_system.spi.social.social_client_provider_adapter import SocialClientProviderAdapter

VALID_CONFIG = {
    "redirect_uri": "https://app.example/callback",
    "scopes": ["snsapi_base"],
    "pkce": False,
    "options": {},
    "credentials": {},
}


async def test_disabled_auth_hides_login_providers_without_querying_clients():
    service = SocialClientServiceImpl()
    service.auth = SimpleNamespace(settings=SimpleNamespace(enabled=False))
    service.social_client_mapper = SimpleNamespace(select_list_by_status=AsyncMock())
    assert await service.get_login_providers() == []
    service.social_client_mapper.select_list_by_status.assert_not_awaited()


def test_social_types_cover_every_builtin_auth_source_and_callback_contract():
    registry = AuthProviderRegistry()
    service = SocialClientServiceImpl()
    service.auth = SimpleNamespace(
        registry=registry, callback_parameter=lambda source: registry.get(source).callback_code
    )
    choices = service.get_provider_types()
    assert {item.source for item in choices} == {item.source for item in registry.capabilities()}
    assert len(choices) == len({item.type for item in choices}) == 36
    assert {item.source for item in choices if item.mode == "native"} == {
        "WECHAT_MINI_PROGRAM",
        "QQ_MINI_PROGRAM",
    }
    callbacks = {item.source: item.code_parameter for item in choices}
    assert callbacks["DINGTALK_V2"] == "authCode"
    assert callbacks["ALIPAY"] == "auth_code"
    assert callbacks["WECHAT_ENTERPRISE"] == "code"


def test_provider_types_return_chinese_names_and_keep_auth_identifiers():
    expected_names = {
        10: "支付宝",
        20: "钉钉",
        30: "企业微信",
        31: "微信公众号",
        32: "微信开放平台",
        33: "微信小程序",
        34: "企业微信(V2)",
        40: "支付宝(证书)",
        41: "阿里云",
        42: "Apple",
        43: "百度",
        44: "CSDN",
        45: "钉钉(账号)",
        46: "钉钉(V2)",
        47: "Discord",
        48: "抖音",
        49: "饿了么",
        50: "飞书",
        51: "Gitee",
        52: "GitLab",
        53: "GitHub",
        54: "Google",
        55: "华为",
        56: "华为(V3)",
        57: "京东",
        58: "LinkedIn",
        59: "美团",
        60: "Microsoft",
        61: "QQ 小程序",
        62: "QQ",
        63: "Slack",
        64: "淘宝",
        65: "今日头条",
        66: "企业微信(自建应用)",
        67: "微博",
        68: "小米",
    }
    registry = AuthProviderRegistry()
    service = SocialClientServiceImpl()
    service.auth = SimpleNamespace(
        registry=registry, callback_parameter=lambda source: registry.get(source).callback_code
    )
    choices = service.get_provider_types()

    assert {item.type: item.name for item in choices} == expected_names
    assert {entry.code: entry.label for entry in SocialTypeEnum} == {
        entry.code: entry.name for entry in SocialTypeEnum
    }
    assert {item.type: item.source for item in choices} == {
        entry.code: entry.auth_source for entry in SocialTypeEnum
    }
    assert SocialTypeEnum.WECHAT_ENTERPRISE_V2.label == "WECHAT_ENTERPRISE_V2"
    assert SocialTypeEnum.WECHAT_ENTERPRISE_V2.auth_source == "WECHAT_ENTERPRISE_WEB"


def test_empty_auth_config_is_a_valid_shape():
    config = SocialAuthConfig.model_validate({})
    assert config.redirect_uri is None and config.scopes == ()
    assert config.pkce is False and config.options == {} and config.credentials == {}


@pytest.mark.parametrize(
    "value",
    [
        {"redirectUri": "https://app.example/callback"},
        {"scopes": "snsapi_base"},
        {"credentials": {"alipay_public_key": 1}},
    ],
)
def test_stored_auth_config_errors_stay_inside_auth_contract(value):
    with pytest.raises(AuthException) as failure:
        SocialClientProviderAdapter._auth_config(value)
    assert failure.value.error_code == AuthErrorCodes.CONFIG
    assert failure.value.outcome == "not_sent"


def test_stored_auth_config_accepts_declared_fields():
    config = SocialClientProviderAdapter._auth_config(VALID_CONFIG)
    assert config.redirect_uri == "https://app.example/callback" and config.scopes == (
        "snsapi_base",
    )


@pytest.mark.parametrize(
    "value",
    [
        {"redirectUri": "https://app.example/callback"},
        {"scopes": "snsapi_base"},
        {"credentials": {"alipay_public_key": 1}},
    ],
)
def test_saving_invalid_auth_config_reports_fields_without_values(value):
    with pytest.raises(ServiceException) as failure:
        SocialClientServiceImpl._validate_auth_config(value)
    assert failure.value.error_code == ErrorCodeConstants.SOCIAL_CLIENT_AUTH_CONFIG_INVALID
    assert "https://app.example/callback" not in failure.value.msg
    assert "alipay_public_key" not in failure.value.msg or "credentials" in failure.value.msg


def test_saving_declared_auth_config_passes():
    SocialClientServiceImpl._validate_auth_config(VALID_CONFIG)


@pytest.mark.parametrize("value", [{}, {"credentials": {}}, VALID_CONFIG])
def test_channels_without_vendor_credentials_can_be_saved(value):
    """多数渠道不需要额外凭据；空 credentials 在创建和更新两条路径都必须放行。"""
    SocialClientServiceImpl._validate_auth_config(value)


def test_blank_vendor_credential_reports_business_error():
    with pytest.raises(ServiceException) as failure:
        SocialClientServiceImpl._validate_auth_config(
            {**VALID_CONFIG, "credentials": {"alipay_secret": "  "}}
        )
    assert failure.value.error_code == ErrorCodeConstants.SOCIAL_CLIENT_AUTH_CONFIG_INVALID
    assert "alipay_secret" in failure.value.msg


async def test_auth_user_sends_the_channel_callback_parameter(monkeypatch):
    captured = {}

    class FakeAuthService:
        @staticmethod
        def callback_parameter(source):
            return "auth_code" if source == "ALIPAY" else "code"

        @staticmethod
        async def complete(application_id, source, parameters, *, binding):
            captured.update(
                application_id=application_id,
                source=source,
                parameters=list(parameters),
                binding=binding,
            )
            return "auth-result"

    monkeypatch.setattr(
        RequestContext,
        "current",
        staticmethod(
            lambda: SimpleNamespace(
                connection=SimpleNamespace(cookies={"system_social_binding": "b" * 48})
            )
        ),
    )
    service = SocialClientServiceImpl()
    service.auth = FakeAuthService()
    service.settings = SimpleNamespace(application_id="dushan")
    result = await service.get_auth_user(SocialTypeEnum.ALIPAY.code, 2, "vendor-code", "state")
    assert result == "auth-result"
    assert captured["binding"] == "b" * 48
    assert captured["parameters"] == [("auth_code", "vendor-code"), ("state", "state")]
    assert captured["application_id"] == "dushan-admin" and captured["source"] == "ALIPAY"


async def test_social_user_api_get_by_user_id_allows_none_return_type_and_value():
    """SocialUserApi 与其实现均声明 get_social_user_by_user_id 可返回 None，且未绑定时返回 None。"""
    expected_return = SocialUserRespDTO | None
    assert get_type_hints(SocialUserApi.get_social_user_by_user_id)["return"] == expected_return
    assert get_type_hints(SocialUserApiImpl.get_social_user_by_user_id)["return"] == expected_return

    api = SocialUserApiImpl()
    api.social_user_service = SimpleNamespace(
        get_social_user_by_user_id=AsyncMock(return_value=None)
    )
    result = await api.get_social_user_by_user_id(2, 1001, SocialTypeEnum.GITHUB.code)
    assert result is None
    api.social_user_service.get_social_user_by_user_id.assert_awaited_once_with(
        2, 1001, SocialTypeEnum.GITHUB.code
    )

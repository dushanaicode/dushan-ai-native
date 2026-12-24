from __future__ import annotations

import asyncio
import hashlib
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from framework.common.dates import DateTimeOptions, DateUtils
from framework.common.enums import ApplicationEnvironmentEnum, StatusEnum, UserTypeEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.page import DataPaginator, PageSettings
from framework.starter_auth.public import (
    AuthorizationRequest,
    AuthResult,
    AuthTokens,
    ExternalIdentity,
)
from framework.starter_data_permission.config.data_permission_settings import DataPermissionSettings
from framework.starter_data_permission.core.data_access_provider_adapter import (
    DataAccessProviderAdapter,
)
from framework.starter_data_permission.core.data_permission_policy import DataPermissionPolicy
from framework.starter_data_permission.core.data_permission_registry import DataPermissionRegistry
from framework.starter_data_permission.core.data_permission_service import DataPermissionService
from framework.starter_data_permission.public import (
    DataPermissionErrorCodes,
    DataPermissionException,
)
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_ip.config.ip_settings import IpSettings
from framework.starter_job.public import JobContext, JobTriggerKind
from framework.starter_security.config.security_settings import SecuritySettings
from framework.starter_security.context.security_context import SecurityContext
from framework.starter_security.core.password_encoder import PasswordEncoder
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.definitions.constants.security_error_codes import (
    SecurityErrorCodes,
)
from framework.starter_security.exception.security_exception import SecurityException
from framework.starter_security.integration.security_access import SecurityAccess
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.public import RequestContext
from framework.starter_web.routing.route_policy import RoutePolicy
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_member.config.member_auth_settings import MemberAuthSettings
from module_member.controller.admin.user.vo.member_user_update_req_vo import MemberUserUpdateReqVO
from module_member.controller.app.auth.vo.app_auth_member_sms_send_req_vo import (
    AppAuthMemberSmsSendReqVO,
)
from module_member.dal.dataobject.identity.member_identity_do import MemberIdentityDO
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.point.member_point_account_do import MemberPointAccountDO
from module_member.dal.dataobject.point.member_point_record_do import MemberPointRecordDO
from module_member.dal.dataobject.profile.member_profile_index_do import MemberProfileIndexDO
from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO
from module_member.dal.dataobject.signin.member_sign_in_config_do import MemberSignInConfigDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.identity.member_identity_mapper import MemberIdentityMapper
from module_member.dal.mapper.level.member_level_mapper import MemberLevelMapper
from module_member.dal.mapper.point.member_point_account_mapper import MemberPointAccountMapper
from module_member.dal.mapper.point.member_point_record_mapper import MemberPointRecordMapper
from module_member.dal.mapper.profile.member_profile_index_mapper import MemberProfileIndexMapper
from module_member.dal.mapper.segment.member_segment_mapper import MemberSegmentMapper
from module_member.dal.mapper.signin.member_sign_in_config_mapper import MemberSignInConfigMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.point.member_point_action_enum import MemberPointActionEnum
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)
from module_member.job.point.member_point_expire_job import MemberPointExpireJob
from module_member.job.point.member_point_expire_parameters import MemberPointExpireParameters
from module_member.job.segment.member_segment_calculate_job import MemberSegmentCalculateJob
from module_member.job.segment.member_segment_calculate_parameters import (
    MemberSegmentCalculateParameters,
)
from module_member.router import routers as member_routers
from module_member.service.auth.member_auth_service import MemberAuthService
from module_member.service.auth.member_auth_service_impl import MemberAuthServiceImpl
from module_member.service.identity.member_identity_service_impl import MemberIdentityServiceImpl
from module_member.service.level.member_level_service import MemberLevelService
from module_member.service.level.member_level_service_impl import MemberLevelServiceImpl
from module_member.service.point.member_point_account_service_impl import (
    MemberPointAccountServiceImpl,
)
from module_member.service.segment.member_segment_service import MemberSegmentService
from module_member.service.segment.member_segment_service_impl import MemberSegmentServiceImpl
from module_member.service.signin.member_sign_in_config_service import MemberSignInConfigService
from module_member.service.signin.member_sign_in_config_service_impl import (
    MemberSignInConfigServiceImpl,
)
from module_member.service.social.member_social_user_service_impl import (
    MemberSocialUserServiceImpl,
)
from module_member.service.user.member_user_service import MemberUserService
from module_member.service.user.member_user_service_impl import MemberUserServiceImpl
from module_member.spi.member.member_auth_subject_provider_adapter import (
    MemberAuthSubjectProviderAdapter,
)
from module_member.spi.workload.member_workload_capability_provider import (
    MemberWorkloadCapabilityProvider,
)
from module_system.api.auth.auth_security_api import AuthSecurityApi
from module_system.api.auth.auth_security_api_impl import AuthSecurityApiImpl
from module_system.api.auth.workload_api_impl import WorkloadApiImpl
from module_system.api.logger.login_log_api_impl import LoginLogApiImpl
from module_system.api.oauth2.oauth2_token_api_impl import OAuth2TokenApiImpl
from module_system.api.sms.sms_code_api_impl import SmsCodeApiImpl
from module_system.api.social.social_client_api_impl import SocialClientApiImpl
from module_system.api.social.social_user_api_impl import SocialUserApiImpl
from module_system.config.login_lock_settings import LoginLockSettings
from module_system.config.password_policy_settings import PasswordPolicySettings
from module_system.config.system_settings import SystemSettings
from module_system.dal.dataobject.logger.login_log_do import LoginLogDO
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
from module_system.dal.dataobject.sms.sms_channel_do import SmsChannelDO
from module_system.dal.dataobject.sms.sms_code_do import SmsCodeDO
from module_system.dal.dataobject.sms.sms_log_do import SmsLogDO
from module_system.dal.dataobject.sms.sms_template_do import SmsTemplateDO
from module_system.dal.dataobject.social.social_client_do import SocialClientDO
from module_system.dal.dataobject.social.social_user_bind_do import SocialUserBindDO
from module_system.dal.dataobject.social.social_user_do import SocialUserDO
from module_system.dal.mapper.logger.login_log_mapper import LoginLogMapper
from module_system.dal.mapper.oauth2.oauth2_access_token_mapper import OAuth2AccessTokenMapper
from module_system.dal.mapper.oauth2.oauth2_client_mapper import OAuth2ClientMapper
from module_system.dal.mapper.oauth2.oauth2_refresh_token_mapper import OAuth2RefreshTokenMapper
from module_system.dal.mapper.sms.sms_channel_mapper import SmsChannelMapper
from module_system.dal.mapper.sms.sms_code_mapper import SmsCodeMapper
from module_system.dal.mapper.sms.sms_log_mapper import SmsLogMapper
from module_system.dal.mapper.sms.sms_template_mapper import SmsTemplateMapper
from module_system.dal.mapper.social.social_client_mapper import SocialClientMapper
from module_system.dal.mapper.social.social_user_bind_mapper import SocialUserBindMapper
from module_system.dal.mapper.social.social_user_mapper import SocialUserMapper
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum
from module_system.framework.sms.config.sms_captcha_settings import SmsCaptchaSettings
from module_system.service.auth.password_policy_service_impl import PasswordPolicyServiceImpl
from module_system.service.logger.login_log_service_impl import LoginLogServiceImpl
from module_system.service.oauth2.oauth2_client_service_impl import OAuth2ClientServiceImpl
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl
from module_system.service.sms.sms_channel_service_impl import SmsChannelServiceImpl
from module_system.service.sms.sms_code_service_impl import SmsCodeServiceImpl
from module_system.service.sms.sms_log_service_impl import SmsLogServiceImpl
from module_system.service.sms.sms_send_service_impl import SmsSendServiceImpl
from module_system.service.sms.sms_template_service_impl import SmsTemplateServiceImpl
from module_system.service.social.social_client_service_impl import SocialClientServiceImpl
from module_system.service.social.social_user_service_impl import SocialUserServiceImpl
from module_system.service.workload.system_workload_service_impl import SystemWorkloadServiceImpl
from module_system.spi.auth.system_public_request_context_provider import (
    SystemPublicRequestContextProvider,
)
from module_system.spi.member.member_auth_subject_provider import MemberAuthSubjectProvider
from module_system.spi.permission.system_data_exemption_provider import SystemDataExemptionProvider
from module_system.spi.social.social_client_provider_adapter import SocialClientProviderAdapter
from module_system.spi.workload.system_workload_capability_provider import (
    SystemWorkloadCapabilityProvider,
)

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


@pytest.fixture
async def public_workload_env(tmp_path, monkeypatch):
    """基于真实 SQLite、真实 SystemPublicRequestContextProvider 与真实 SystemWorkloadServiceImpl 装配公开链路。"""
    db_path = tmp_path / "member_public_workload.sqlite"
    url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    values = ConfigFactory.values()
    models_cfg = values["config"]["models"]

    db_settings = DatabaseSettings.model_validate(
        {
            **models_cfg["database"],
            "enabled": True,
            "health_check_enabled": False,
            "slow_query_enabled": False,
            "id_strategy": "snowflake",
            "snowflake_machine_id": 927,
            "sources": [
                {
                    "name": "primary",
                    "url": url,
                    "role": "primary",
                    "weight": 100,
                    "pool": None,
                    "tls": None,
                }
            ],
        }
    )
    page_settings = PageSettings.model_validate(values["page"])
    date_utils = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime"))
    sec_settings = SecuritySettings.model_validate(
        {
            **models_cfg["security"],
            "enabled": True,
            "permission_cache_enabled": False,
            "domains": ["admin", "member"],
            "default_domain": "admin",
        }
    )
    dp_settings = DataPermissionSettings.model_validate(
        {**models_cfg["data_permission"], "enabled": True, "cache_enabled": False}
    )
    system_settings = SystemSettings.model_validate(
        {
            **models_cfg["system"],
            "workload_credential": "m" * 32,
            "message_signing_key": "k" * 32,
            "allowed_origins": ["http://testserver"],
        }
    )
    member_auth_settings = MemberAuthSettings.model_validate(
        {**models_cfg["member_auth"], "refresh_cookie_secure": False}
    )
    password_policy_settings = PasswordPolicySettings.model_validate(
        {**models_cfg["password_policy"], "weak_password_check_enabled": False}
    )
    login_lock_settings = LoginLockSettings.model_validate(
        {**models_cfg["login_lock"], "enabled": False}
    )
    sms_captcha_settings = SmsCaptchaSettings.model_validate(
        {**models_cfg["sms_captcha"], "send_frequency": 1, "send_maximum_quantity_per_day": 100}
    )
    ip_settings = IpSettings.model_validate({**models_cfg["ip"], "enabled": False})

    do_models = (
        OAuth2ClientDO,
        OAuth2RefreshTokenDO,
        OAuth2AccessTokenDO,
        LoginLogDO,
        SmsChannelDO,
        SmsTemplateDO,
        SmsCodeDO,
        SmsLogDO,
        SocialClientDO,
        SocialUserDO,
        SocialUserBindDO,
        MemberUserDO,
        MemberIdentityDO,
        MemberLevelDO,
        MemberSignInConfigDO,
        MemberPointAccountDO,
        MemberPointRecordDO,
        MemberSegmentDO,
        MemberProfileIndexDO,
    )
    schema_engine = create_async_engine(url)
    try:
        async with schema_engine.begin() as conn:
            for model in do_models:
                await conn.run_sync(model.__table__.create)
    finally:
        await schema_engine.dispose()

    database = SessionProvider(db_settings)
    sql_paginator = SqlPaginator(page_settings)
    data_paginator = DataPaginator(page_settings)
    encoder = PasswordEncoder(sec_settings)

    application = SimpleNamespace()
    execution_var: ContextVar = ContextVar("member_public_workload_exec", default=None)

    async def run_isolated(callback):
        binding = SimpleNamespace(application=application, active=True)
        token = execution_var.set(binding)
        try:
            return await callback()
        finally:
            binding.active = False
            execution_var.reset(token)

    application.tasks = SimpleNamespace(run_isolated=run_isolated)
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)
    monkeypatch.setattr(ApplicationContext, "current_execution", execution_var.get)

    security_context = SecurityContext(application)

    dp_registry = DataPermissionRegistry(do_models)
    dp_service = DataPermissionService(dp_settings, security_context, None, None)
    dp_policy = DataPermissionPolicy(dp_registry, dp_service)

    workloads = SystemWorkloadServiceImpl()
    workloads.settings = system_settings
    workloads.security_settings = sec_settings
    workloads.capability_providers = [
        SystemWorkloadCapabilityProvider(),
        MemberWorkloadCapabilityProvider(),
    ]
    workloads.load_capability_providers()

    exemption_provider = SystemDataExemptionProvider()
    exemption_provider.workloads = workloads
    dp_service.exemptions = exemption_provider

    def _wire_mapper(cls):
        inst = cls()
        inst.session_provider = database
        inst.paginator = sql_paginator
        return inst

    oauth2_client_mapper = _wire_mapper(OAuth2ClientMapper)
    oauth2_access_mapper = _wire_mapper(OAuth2AccessTokenMapper)
    oauth2_refresh_mapper = _wire_mapper(OAuth2RefreshTokenMapper)
    login_log_mapper = _wire_mapper(LoginLogMapper)
    sms_channel_mapper = _wire_mapper(SmsChannelMapper)
    sms_template_mapper = _wire_mapper(SmsTemplateMapper)
    sms_code_mapper = _wire_mapper(SmsCodeMapper)
    sms_log_mapper = _wire_mapper(SmsLogMapper)
    social_client_mapper = _wire_mapper(SocialClientMapper)
    social_user_mapper = _wire_mapper(SocialUserMapper)
    social_user_bind_mapper = _wire_mapper(SocialUserBindMapper)
    member_user_mapper = _wire_mapper(MemberUserMapper)
    member_identity_mapper = _wire_mapper(MemberIdentityMapper)
    member_level_mapper = _wire_mapper(MemberLevelMapper)
    member_sign_in_config_mapper = _wire_mapper(MemberSignInConfigMapper)
    member_point_account_mapper = _wire_mapper(MemberPointAccountMapper)
    member_point_record_mapper = _wire_mapper(MemberPointRecordMapper)
    member_segment_mapper = _wire_mapper(MemberSegmentMapper)
    member_profile_index_mapper = _wire_mapper(MemberProfileIndexMapper)

    member_subject_provider = MemberAuthSubjectProviderAdapter()
    member_subject_provider.database = database

    oauth2_client_service = OAuth2ClientServiceImpl()
    oauth2_client_service.oauth2_client_mapper = oauth2_client_mapper
    oauth2_client_service.database = database

    oauth2_token_service = OAuth2TokenServiceImpl()
    oauth2_token_service.workloads = workloads
    oauth2_token_service.database = database
    oauth2_token_service.settings = sec_settings
    oauth2_token_service.clients = oauth2_client_service
    oauth2_token_service.access_tokens = oauth2_access_mapper
    oauth2_token_service.refresh_tokens = oauth2_refresh_mapper
    oauth2_token_service.cache = SimpleNamespace(
        cache_token=AsyncMock(),
        delete_many=AsyncMock(),
    )
    oauth2_token_service.ip_locations = SimpleNamespace(lookup=AsyncMock(return_value=None))
    oauth2_token_service.ip_settings = ip_settings

    oauth2_token_api = OAuth2TokenApiImpl()
    oauth2_token_api.oauth2_token_service = oauth2_token_service
    oauth2_token_api.oauth2_client_service = oauth2_client_service

    login_log_service = LoginLogServiceImpl()
    login_log_service.login_log_mapper = login_log_mapper
    login_log_api = LoginLogApiImpl()
    login_log_api.login_log_service = login_log_service

    sms_channel_service = SmsChannelServiceImpl()
    sms_channel_service.settings = system_settings
    sms_channel_service.sms_channel_mapper = sms_channel_mapper
    sms_channel_service.sms_template_mapper = sms_template_mapper
    sms_channel_service.environment = ApplicationEnvironmentEnum.DEVELOPMENT

    sms_template_service = SmsTemplateServiceImpl()
    sms_template_service.database = database
    sms_template_service.sms_template_mapper = sms_template_mapper
    sms_template_service.sms_channel_service = sms_channel_service
    sms_template_service.environment = ApplicationEnvironmentEnum.DEVELOPMENT

    sms_log_service = SmsLogServiceImpl()
    sms_log_service.sms_log_mapper = sms_log_mapper
    sms_log_service.date_utils = date_utils

    sms_send_service = SmsSendServiceImpl()
    sms_send_service.sms_channel_service = sms_channel_service
    sms_send_service.sms_template_service = sms_template_service
    sms_send_service.sms_log_service = sms_log_service
    sms_send_service.sms_producer = SimpleNamespace(send_sms_message=AsyncMock())
    sms_send_service.environment = ApplicationEnvironmentEnum.DEVELOPMENT

    @asynccontextmanager
    async def _noop_lock(*_args, **_kwargs):
        yield

    sms_code_service = SmsCodeServiceImpl()
    sms_code_service.mapper = sms_code_mapper
    sms_code_service.sender = sms_send_service
    sms_code_service.settings = sms_captcha_settings
    sms_code_service.system_settings = system_settings
    sms_code_service.database = database
    sms_code_service.locks = SimpleNamespace(with_lock=_noop_lock)
    sms_code_service.cache = SimpleNamespace(eval_atomic=AsyncMock(return_value=1))
    sms_code_service.dates = date_utils
    sms_code_service.environment = ApplicationEnvironmentEnum.DEVELOPMENT

    sms_code_api = SmsCodeApiImpl()
    sms_code_api.sms_code_service = sms_code_service

    # 社交回调中转缓存使用内存字典，数据库和工作负载走真实链路。
    social_cache_store: dict[tuple[str, str], object] = {}

    async def _cache_get(cache_key, identifier):
        key = (cache_key.key, identifier)
        if key in social_cache_store:
            return SimpleNamespace(hit=True, value=social_cache_store[key])
        return SimpleNamespace(hit=False, value=None)

    async def _cache_set(cache_key, identifier, value, ttl_seconds=None):
        social_cache_store[(cache_key.key, identifier)] = value

    async def _cache_delete(cache_key, identifier):
        return 1 if social_cache_store.pop((cache_key.key, identifier), None) is not None else 0

    social_cache = SimpleNamespace(get=_cache_get, set=_cache_set, delete=_cache_delete)

    social_client_provider = SocialClientProviderAdapter()
    social_client_provider.mapper = social_client_mapper
    social_client_provider.settings = sec_settings

    social_state_value = "a" * 64

    async def _auth_begin(application_id, source, *, binding):
        return AuthorizationRequest(
            url=f"https://oauth.example/{source}?state={social_state_value}",
            state=social_state_value,
            expires_in=300,
        )

    async def _auth_complete(application_id, source, params, *, binding):
        openid = "wx-new" if dict(params)["code"] == "wx-rebind" else "wx-openid-public-1"
        return AuthResult(
            identity=ExternalIdentity(
                application_id=application_id,
                source=source,
                client_id="wx-mp-app-id",
                subject=openid,
                subject_type="openid",
                nickname="微信访客",
                avatar="https://cdn.example.com/wx.png",
                raw={"openid": openid},
            ),
            tokens=AuthTokens(
                application_id=application_id,
                source=source,
                client_id="wx-mp-app-id",
                access_token=SecretStr("ext-access-token"),
            ),
        )

    auth_service_stub = SimpleNamespace(
        settings=SimpleNamespace(enabled=True),
        registry=SimpleNamespace(capability=lambda _source: SimpleNamespace(mode="browser")),
        callback_parameter=lambda _source: "code",
        begin=AsyncMock(side_effect=_auth_begin),
        complete=AsyncMock(side_effect=_auth_complete),
    )

    social_client_service = SocialClientServiceImpl()
    social_client_service.social_client_mapper = social_client_mapper
    social_client_service.cache_handler = social_cache
    social_client_service.auth = auth_service_stub
    social_client_service.settings = sec_settings
    social_client_service.clients = social_client_provider
    social_client_service._get_jsapi_ticket = AsyncMock(return_value="jsapi-ticket-mock")

    social_client_api = SocialClientApiImpl()
    social_client_api.social_client_service = social_client_service

    social_user_service = SocialUserServiceImpl()
    social_user_service.social_user_mapper = social_user_mapper
    social_user_service.social_user_bind_mapper = social_user_bind_mapper
    social_user_service.social_client_service = social_client_service
    social_user_service.permission_service = SimpleNamespace(
        require_user_writable=AsyncMock(),
        has_any_roles=AsyncMock(return_value=False),
    )

    social_user_api = SocialUserApiImpl()
    social_user_api.social_user_service = social_user_service
    social_user_api.social_user_mapper = social_user_mapper
    social_user_api.social_user_bind_mapper = social_user_bind_mapper
    social_user_api.permission_service = social_user_service.permission_service
    social_user_api.security_settings = sec_settings

    password_policy_service = PasswordPolicyServiceImpl(password_policy_settings, system_settings)
    auth_security_api = AuthSecurityApiImpl()
    auth_security_api.password_policy_settings = password_policy_settings
    auth_security_api.password_policy_service = password_policy_service
    auth_security_api.captcha_service = SimpleNamespace(verification=AsyncMock(return_value=True))
    auth_security_api.login_lock_settings = login_lock_settings
    auth_security_api.login_locks = SimpleNamespace(
        remaining_seconds=AsyncMock(return_value=0),
        record_failure=AsyncMock(return_value=0),
        record_success=AsyncMock(return_value=0),
    )
    auth_security_api.system_settings = system_settings

    workload_api = WorkloadApiImpl()
    workload_api.workloads = workloads

    segment_service = MemberSegmentServiceImpl()
    segment_service.segment_mapper = member_segment_mapper
    segment_service.member_user_mapper = member_user_mapper
    segment_service.segment_cache_dao = SimpleNamespace(
        capture_generation=AsyncMock(return_value=()),
        get_user_ids=AsyncMock(return_value=None),
        publish_user_ids=AsyncMock(return_value=True),
        delete_segment=AsyncMock(return_value=0),
        delete_segments=AsyncMock(return_value=0),
    )
    segment_service.database = database
    segment_service.paginator = data_paginator

    member_identity_service = MemberIdentityServiceImpl()
    member_identity_service.member_identity_mapper = member_identity_mapper
    member_identity_service.member_user_mapper = member_user_mapper

    member_social_user_service = MemberSocialUserServiceImpl()
    member_social_user_service.member_user_mapper = member_user_mapper
    member_social_user_service.member_identity_service = member_identity_service
    member_social_user_service.social_user_api = social_user_api

    member_auth_service = MemberAuthServiceImpl()
    member_auth_service.member_user_mapper = member_user_mapper
    member_auth_service.member_identity_mapper = member_identity_mapper
    member_auth_service.member_social_user_service = member_social_user_service
    member_auth_service.member_segment_service = segment_service
    member_auth_service.oauth2_token_api = oauth2_token_api
    member_auth_service.sms_code_api = sms_code_api
    member_auth_service.social_client_api = social_client_api
    member_auth_service.social_user_api = social_user_api
    member_auth_service.login_log_api = login_log_api
    member_auth_service.auth_security_api = auth_security_api
    member_auth_service.workloads = workload_api
    member_auth_service.passwords = encoder
    member_auth_service.settings = member_auth_settings
    await member_auth_service.initialize_dummy_password()

    member_user_service = MemberUserServiceImpl()
    member_user_service.member_user_mapper = member_user_mapper
    member_user_service.member_identity_service = member_identity_service
    member_user_service.member_segment_service = segment_service
    member_user_service.auth_security_api = auth_security_api
    member_user_service.sms_code_api = sms_code_api
    member_user_service.oauth2_token_api = oauth2_token_api
    member_user_service.passwords = encoder

    member_level_service = MemberLevelServiceImpl()
    member_level_service.member_level_mapper = member_level_mapper
    member_level_service.member_user_mapper = member_user_mapper
    member_level_service.member_segment_service = segment_service
    member_level_service.file_api = SimpleNamespace(
        is_public_image_url=AsyncMock(return_value=True)
    )
    member_level_service.locks = SimpleNamespace(with_lock=_noop_lock)

    member_sign_in_config_service = MemberSignInConfigServiceImpl()
    member_sign_in_config_service.member_sign_in_config_mapper = member_sign_in_config_mapper

    member_point_account_service = MemberPointAccountServiceImpl()
    member_point_account_service.member_point_account_mapper = member_point_account_mapper
    member_point_account_service.member_point_record_mapper = member_point_record_mapper
    member_point_account_service.member_user_mapper = member_user_mapper
    member_point_account_service.member_segment_service = segment_service
    member_point_account_service.database = database
    member_point_account_service.date_utils = date_utils

    point_expire_job = MemberPointExpireJob()
    point_expire_job.member_point_account_service = member_point_account_service

    segment_calculate_job = MemberSegmentCalculateJob()
    segment_calculate_job.segment_service = segment_service

    # 公开请求由 SecurityService 绑定工作负载和表动作权限。
    security = SecurityService(sec_settings, None, None, None, security_context)

    await security.open(
        workloads=SimpleNamespace(authenticate=workloads.authenticate),
        data_access=DataAccessProviderAdapter(dp_service),
    )

    public_contexts = SystemPublicRequestContextProvider()
    public_contexts.settings = system_settings
    public_contexts.workloads = workloads

    services = {
        SessionProvider: database,
        SecurityService: security,
        SecurityContext: security_context,
        MemberAuthSubjectProvider: member_subject_provider,
        MemberAuthService: member_auth_service,
        MemberAuthSettings: member_auth_settings,
        AuthSecurityApi: auth_security_api,
        MemberUserService: member_user_service,
        MemberLevelService: member_level_service,
        MemberSignInConfigService: member_sign_in_config_service,
        MemberSegmentService: segment_service,
    }
    application.container = SimpleNamespace(
        get=lambda iface: services[iface],
        get_optional=lambda iface: services.get(iface),
    )
    application.get_bean = lambda iface: services[iface]
    monkeypatch.setattr(ApplicationContext, "lookup", lambda iface: services[iface])

    app = FastAPI()
    app.state.security = security
    app.state.application_context = application
    app.state.protection = SimpleNamespace(
        rate_limiter=SimpleNamespace(
            acquire=AsyncMock(return_value=SimpleNamespace(allowed=True, retry_after=0))
        )
    )
    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = None

    @app.exception_handler(DataPermissionException)
    async def _handle_permission(_request: Request, exc: DataPermissionException):
        status_code = 403 if exc.error_code is DataPermissionErrorCodes.DENIED else 400
        return JSONResponse(
            status_code=status_code,
            content={"code": exc.error_code.code, "message": exc.msg, "data": None, "error": None},
        )

    @app.exception_handler(SecurityException)
    async def _handle_security(_request: Request, exc: SecurityException):
        status_code = 403 if exc.error_code is SecurityErrorCodes.DENIED else 401
        return JSONResponse(
            status_code=status_code,
            content={"code": exc.error_code.code, "message": exc.msg, "data": None, "error": None},
        )

    @app.exception_handler(ServiceException)
    async def _handle_service(_request: Request, exc: ServiceException):
        status_code = 403 if exc.error_code is GlobalErrorCodeConstants.DEMO_DENY else 200
        return JSONResponse(
            status_code=status_code,
            content={"code": exc.error_code.code, "message": exc.msg, "data": None, "error": None},
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation(_request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content={"code": 400, "errors": exc.errors()})

    @app.middleware("http")
    async def _bind_execution(request: Request, call_next):
        token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            return await call_next(request)
        finally:
            execution_var.reset(token)

    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)

    access_guard = SecurityAccess(public_contexts=public_contexts, service=security)
    registrar = RouteRegistrar(app, access_provider=access_guard)
    registrar.policy_validator = access_guard.validate_policy
    registrar.public_context_parameters = public_contexts.parameters
    for router in member_routers:
        registrar.include(RouterRegistration(router=router))
    registrar.seal()

    async with database.lifespan():
        for entry in database._registry.entries.values():

            @event.listens_for(entry.engine.sync_engine, "connect")
            def _fk_on(dbapi_conn, _):
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

        # 造数：OAuth2 会员客户端、短信渠道与模板、社交客户端、等级、签到规则、会员与积分/分群
        exec_token = execution_var.set(SimpleNamespace(application=application, active=True))
        try:
            with database.scope(account_id="seed"):
                await oauth2_client_mapper.insert(
                    OAuth2ClientDO(
                        client_id="member",
                        secret="member-secret",
                        name="会员端",
                        logo="https://cdn.example.com/logo.png",
                        status=StatusEnum.ENABLE.code,
                        user_type=UserTypeEnum.MEMBER.code,
                        access_token_validity_seconds=1800,
                        refresh_token_validity_seconds=86400,
                        redirect_uris=["https://app.example.com/cb"],
                        authorized_grant_types=["password", "refresh_token"],
                        scopes=[],
                    )
                )
                channel = await sms_channel_mapper.insert(
                    SmsChannelDO(
                        signature="渡山测试",
                        code="ALIYUN",
                        status=StatusEnum.ENABLE.code,
                        api_key="key",
                        api_secret="secret",
                    )
                )
                for scene in (
                    SmsSceneEnum.MEMBER_LOGIN,
                    SmsSceneEnum.MEMBER_RESET_PASSWORD,
                ):
                    await sms_template_mapper.insert(
                        SmsTemplateDO(
                            type=1,
                            status=StatusEnum.ENABLE.code,
                            code=scene.template_code,
                            name=scene.label,
                            content="您的验证码为 {code}",
                            params=["code"],
                            api_template_id=f"api-{scene.code}",
                            channel_id=channel.id,
                            channel_code=channel.code,
                        )
                    )
                await social_client_mapper.insert(
                    SocialClientDO(
                        name="会员微信登录",
                        social_type=SocialTypeEnum.WECHAT_MP.code,
                        user_type=UserTypeEnum.MEMBER.code,
                        client_id="wx-mp-app-id",
                        client_secret="wx-mp-secret",
                        status=StatusEnum.ENABLE.code,
                        auth_config={
                            "redirect_uri": "https://app.example.com/app-api/member/auth/social-callback",
                            "frontend_redirect_uri": "https://app.example.com/social-cb",
                            "scopes": ["snsapi_userinfo"],
                        },
                    )
                )
                password_hash = await encoder.hash("MemberPass123!")
                existing_member = await member_user_mapper.insert(
                    MemberUserDO(
                        mobile="13800138901",
                        password=password_hash,
                        nickname="既有会员",
                        status=StatusEnum.ENABLE.code,
                        credential_revision=1,
                        point=50,
                        experience=0,
                        tag_ids=[],
                    )
                )
                await member_level_mapper.insert(
                    MemberLevelDO(
                        name="黄金会员",
                        level=1,
                        experience=100,
                        discount_percent=95,
                        icon="https://cdn.example.com/gold.png",
                        status=StatusEnum.ENABLE.code,
                    )
                )
                await member_sign_in_config_mapper.insert(
                    MemberSignInConfigDO(
                        day=1,
                        point=20,
                        experience=10,
                        status=StatusEnum.ENABLE.code,
                    )
                )
                await member_point_account_mapper.insert(
                    MemberPointAccountDO(
                        user_id=existing_member.id,
                        balance=50,
                        total_earned=50,
                        total_used=0,
                        total_expired=0,
                        frozen=0,
                        version=0,
                    )
                )
                await member_point_record_mapper.insert(
                    MemberPointRecordDO(
                        user_id=existing_member.id,
                        biz_id="seed-exp-1",
                        biz_type=MemberPointBizTypeEnum.SIGN.code,
                        action=MemberPointActionEnum.ADD.code,
                        title="签到赠送",
                        description="签到赠送 50 积分",
                        point=50,
                        total_point=50,
                        expire_time=datetime(2026, 1, 1, 0, 0, 0),
                        remaining_point=50,
                    )
                )
                await member_segment_mapper.insert(
                    MemberSegmentDO(
                        name="活跃会员分群",
                        status=StatusEnum.ENABLE.code,
                        rule_expression={
                            "logical_operator": "and",
                            "conditions": [{"field": "point", "operator": "gte", "value": 0}],
                            "groups": [],
                        },
                    )
                )
        finally:
            execution_var.reset(exec_token)

        with database.use_session_policy(dp_policy):
            try:
                yield SimpleNamespace(
                    app=app,
                    database=database,
                    workloads=workloads,
                    execution_var=execution_var,
                    application=application,
                    sms_code_mapper=sms_code_mapper,
                    sms_producer=sms_send_service.sms_producer,
                    member_auth_service=member_auth_service,
                    member_user_service=member_user_service,
                    oauth2_refresh_mapper=oauth2_refresh_mapper,
                    social_user_bind_mapper=social_user_bind_mapper,
                    oauth2_access_mapper=oauth2_access_mapper,
                    member_identity_mapper=member_identity_mapper,
                    member_profile_index_mapper=member_profile_index_mapper,
                    point_expire_job=point_expire_job,
                    segment_calculate_job=segment_calculate_job,
                    segment_service=segment_service,
                    social_state_value=social_state_value,
                    social_cache_store=social_cache_store,
                    existing_member=existing_member,
                )
            finally:
                await security.close()
                await dp_service.close()


def _assert_not_unauthorized_resource(resp, label: str) -> None:
    """对公开链上的业务响应核对数据权限拒绝码，跳转响应单独校验。"""
    if resp.status_code != 303 and resp.headers["content-type"].startswith("application/json"):
        assert resp.json()["code"] != DataPermissionErrorCodes.DENIED.code, label


@pytest.mark.parametrize(
    "path",
    [
        "/app-api/member/level/list",
        "/app-api/member/sign-in/config/list",
    ],
)
async def test_member_public_catalog_endpoints_allow_select_under_real_workload(
    public_workload_env, path: str
):
    """公开工作负载允许读取等级和签到规则。"""
    async with AsyncClient(
        transport=ASGITransport(app=public_workload_env.app), base_url="http://testserver"
    ) as client:
        resp = await client.get(path, headers={"Origin": "http://testserver"})
    _assert_not_unauthorized_resource(resp, f"GET {path}")
    assert resp.status_code == 200 and resp.json()["code"] == 0
    assert len(resp.json()["data"]) == 1


async def test_social_auth_redirect_accepts_query_type_under_real_workload(public_workload_env):
    """回归：POST /app-api/member/auth/social-auth-redirect 经真实工作负载接收 Query 整型 type 返回业务结果而非 422。"""
    origin_headers = {"Origin": "http://testserver"}
    async with AsyncClient(
        transport=ASGITransport(app=public_workload_env.app), base_url="http://testserver"
    ) as client:
        resp = await client.post(
            "/app-api/member/auth/social-auth-redirect",
            headers=origin_headers,
            params={
                "type": SocialTypeEnum.WECHAT_MP.code,
                "redirectUri": "https://app.example.com/social-cb",
            },
        )
        invalid_resp = await client.post(
            "/app-api/member/auth/social-auth-redirect",
            headers=origin_headers,
            params={
                "type": 999999,
                "redirectUri": "https://app.example.com/social-cb",
            },
        )
    _assert_not_unauthorized_resource(resp, "POST /auth/social-auth-redirect")
    assert resp.status_code == 200, f"期望 200，实际 {resp.status_code}：{resp.text}"
    payload = resp.json()
    assert payload["code"] == 0
    assert payload["data"].startswith("https://oauth.example/WECHAT_MP?state=")
    assert resp.cookies.get("member_social_binding")
    assert invalid_resp.status_code == 422


async def test_all_member_public_endpoints_pass_real_workload_authorization(public_workload_env):
    """用真实 SystemPublicRequestContextProvider + SystemWorkloadServiceImpl + SQLite 逐个调遍会员全部公开接口。"""
    env = public_workload_env

    discovered_public_routes: set[tuple[str, str]] = set()
    for route in env.app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith("/app-api/member/"):
            continue
        policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
        if policy is not None and not policy.requires_identity:
            for method in route.methods - {"HEAD", "OPTIONS"}:
                discovered_public_routes.add((method, route.path))

    exercised: set[tuple[str, str]] = set()
    origin_headers = {"Origin": "http://testserver"}

    async with AsyncClient(
        transport=ASGITransport(app=env.app), base_url="http://testserver", follow_redirects=False
    ) as client:
        # 1. L1 密码策略
        r_policy = await client.get("/app-api/member/auth/password-policy")
        exercised.add(("GET", "/app-api/member/auth/password-policy"))
        _assert_not_unauthorized_resource(r_policy, "GET /auth/password-policy")
        assert r_policy.status_code == 200 and r_policy.json()["code"] == 0

        # 2-3. L2 公开展示接口（P0 回归核心）：level/list、sign-in/config/list
        r_levels = await client.get("/app-api/member/level/list", headers=origin_headers)
        exercised.add(("GET", "/app-api/member/level/list"))
        _assert_not_unauthorized_resource(r_levels, "GET /level/list")
        assert r_levels.status_code == 200 and r_levels.json()["code"] == 0
        assert len(r_levels.json()["data"]) == 1

        r_sign_cfg = await client.get("/app-api/member/sign-in/config/list", headers=origin_headers)
        exercised.add(("GET", "/app-api/member/sign-in/config/list"))
        _assert_not_unauthorized_resource(r_sign_cfg, "GET /sign-in/config/list")
        assert r_sign_cfg.status_code == 200 and r_sign_cfg.json()["code"] == 0
        assert len(r_sign_cfg.json()["data"]) == 1

        # 4. L2 社交渠道列表
        r_providers = await client.get(
            "/app-api/member/auth/social-providers", headers=origin_headers
        )
        exercised.add(("GET", "/app-api/member/auth/social-providers"))
        _assert_not_unauthorized_resource(r_providers, "GET /auth/social-providers")
        assert r_providers.status_code == 200 and r_providers.json()["code"] == 0
        assert len(r_providers.json()["data"]) == 1

        # 5-7. L2 发送短信码 -> 校验短信码 -> 短信登录（自动建号，覆盖 member_user/member_identity/system_sms_*）
        r_send_login = await client.post(
            "/app-api/member/auth/send-sms-code",
            headers=origin_headers,
            json={"mobile": "13800138902", "scene": SmsSceneEnum.MEMBER_LOGIN.code},
        )
        exercised.add(("POST", "/app-api/member/auth/send-sms-code"))
        _assert_not_unauthorized_resource(r_send_login, "POST /auth/send-sms-code")
        assert r_send_login.status_code == 200 and r_send_login.json()["code"] == 0

        # 从 SQLite 查出刚写入的登录验证码
        exec_token = env.execution_var.set(
            SimpleNamespace(application=env.application, active=True)
        )
        try:
            async with env.workloads.scope("member.auth"):
                sms_row = await env.sms_code_mapper.select_last_by_mobile(
                    "13800138902", SmsSceneEnum.MEMBER_LOGIN.code
                )
        finally:
            env.execution_var.reset(exec_token)
        assert sms_row is not None
        assert len(sms_row.code_digest) == 64
        login_sms_code = env.sms_producer.send_sms_message.await_args.args[0].template_params[
            "code"
        ]

        r_val_sms = await client.post(
            "/app-api/member/auth/validate-sms-code",
            headers=origin_headers,
            json={
                "mobile": "13800138902",
                "code": login_sms_code,
                "scene": SmsSceneEnum.MEMBER_LOGIN.code,
            },
        )
        exercised.add(("POST", "/app-api/member/auth/validate-sms-code"))
        _assert_not_unauthorized_resource(r_val_sms, "POST /auth/validate-sms-code")
        assert r_val_sms.status_code == 200 and r_val_sms.json()["code"] == 0

        r_sms_login = await client.post(
            "/app-api/member/auth/sms-login",
            headers={**origin_headers, "terminal": "40"},
            json={"mobile": "13800138902", "code": login_sms_code},
        )
        exercised.add(("POST", "/app-api/member/auth/sms-login"))
        _assert_not_unauthorized_resource(r_sms_login, "POST /auth/sms-login")
        assert r_sms_login.status_code == 200 and r_sms_login.json()["code"] == 0

        # 8. L2 手机号密码登录
        r_pwd_login = await client.post(
            "/app-api/member/auth/login",
            headers=origin_headers,
            json={"mobile": "13800138901", "password": "MemberPass123!"},
        )
        exercised.add(("POST", "/app-api/member/auth/login"))
        _assert_not_unauthorized_resource(r_pwd_login, "POST /auth/login")
        assert r_pwd_login.status_code == 200 and r_pwd_login.json()["code"] == 0
        refresh_cookie = r_pwd_login.cookies.get("dushan_member_refresh")
        assert refresh_cookie

        # 9. L3 刷新令牌（经 member.auth 工作负载）
        client.cookies.set("dushan_member_refresh", refresh_cookie)
        r_refresh = await client.post(
            "/app-api/member/auth/refresh-token",
            headers={"Origin": "http://testserver"},
        )
        client.cookies.clear()
        exercised.add(("POST", "/app-api/member/auth/refresh-token"))
        _assert_not_unauthorized_resource(r_refresh, "POST /auth/refresh-token")
        assert r_refresh.status_code == 200 and r_refresh.json()["code"] == 0
        new_access_token = r_refresh.json()["data"]["accessToken"]

        # 10. L3 登出（经 member.auth.revoke 工作负载，Bearer 与 Refresh Cookie 双路径均验证）
        r_logout_bearer = await client.post(
            "/app-api/member/auth/logout",
            headers={"Authorization": f"Bearer {new_access_token}", "Origin": "http://testserver"},
        )
        exercised.add(("POST", "/app-api/member/auth/logout"))
        _assert_not_unauthorized_resource(r_logout_bearer, "POST /auth/logout (bearer)")
        assert r_logout_bearer.status_code == 200 and r_logout_bearer.json()["code"] == 0

        # 11-14. L2 社交跳转 -> L1 GET/POST 社交回调 -> L2 MEMBER_SOCIAL_LOGIN 社交登录
        r_redirect = await client.post(
            "/app-api/member/auth/social-auth-redirect",
            headers=origin_headers,
            params={
                "type": SocialTypeEnum.WECHAT_MP.code,
                "redirectUri": "https://app.example.com/social-cb",
            },
        )
        exercised.add(("POST", "/app-api/member/auth/social-auth-redirect"))
        _assert_not_unauthorized_resource(r_redirect, "POST /auth/social-auth-redirect")
        assert r_redirect.status_code == 200 and r_redirect.json()["code"] == 0
        assert r_redirect.json()["data"].startswith("https://oauth.example/WECHAT_MP?state=")
        social_binding = r_redirect.cookies.get("member_social_binding")
        assert social_binding

        r_cb_get = await client.get(
            "/app-api/member/auth/social-callback",
            params={"code": "wx-code-1", "state": env.social_state_value},
        )
        exercised.add(("GET", "/app-api/member/auth/social-callback"))
        _assert_not_unauthorized_resource(r_cb_get, "GET /auth/social-callback")
        assert r_cb_get.status_code == 303

        # 补充一次中转状态后测 POST /social-callback
        relay_key = hashlib.sha256(env.social_state_value.encode()).hexdigest()
        env.social_cache_store[("system:social_callback_relay", relay_key)] = {
            "redirect_uri": "https://app.example.com/social-cb",
            "code_parameter": "code",
        }
        r_cb_post = await client.post(
            "/app-api/member/auth/social-callback",
            data={"code": "wx-code-2", "state": env.social_state_value},
        )
        exercised.add(("POST", "/app-api/member/auth/social-callback"))
        _assert_not_unauthorized_resource(r_cb_post, "POST /auth/social-callback")
        assert r_cb_post.status_code == 303

        client.cookies.set("member_social_binding", social_binding)
        r_social_login = await client.post(
            "/app-api/member/auth/social-login",
            headers={"Origin": "http://testserver", "terminal": "40"},
            json={
                "type": SocialTypeEnum.WECHAT_MP.code,
                "code": "wx-code-login",
                "state": env.social_state_value,
            },
        )
        client.cookies.clear()
        exercised.add(("POST", "/app-api/member/auth/social-login"))
        _assert_not_unauthorized_resource(r_social_login, "POST /auth/social-login")
        assert r_social_login.status_code == 200 and r_social_login.json()["code"] == 0
        social_refresh = r_social_login.cookies.get("dushan_member_refresh")
        assert social_refresh

        # 同步测 Refresh Cookie 登出路径
        client.cookies.set("dushan_member_refresh", social_refresh)
        r_logout_cookie = await client.post(
            "/app-api/member/auth/logout",
            headers={"Origin": "http://testserver"},
        )
        client.cookies.clear()
        _assert_not_unauthorized_resource(r_logout_cookie, "POST /auth/logout (cookie)")
        assert r_logout_cookie.status_code == 200 and r_logout_cookie.json()["code"] == 0

        # 15. L2 微信 JSAPI 签名
        r_jsapi = await client.post(
            "/app-api/member/auth/create-weixin-jsapi-signature",
            headers=origin_headers,
            params={"url": "https://app.example.com/pages/home"},
        )
        exercised.add(("POST", "/app-api/member/auth/create-weixin-jsapi-signature"))
        _assert_not_unauthorized_resource(r_jsapi, "POST /auth/create-weixin-jsapi-signature")
        assert r_jsapi.status_code == 200 and r_jsapi.json()["code"] == 0

        # 16. L2 重置密码
        r_send_reset = await client.post(
            "/app-api/member/auth/send-sms-code",
            headers=origin_headers,
            json={"mobile": "13800138901", "scene": SmsSceneEnum.MEMBER_RESET_PASSWORD.code},
        )
        _assert_not_unauthorized_resource(r_send_reset, "POST /auth/send-sms-code (reset)")
        assert r_send_reset.status_code == 200 and r_send_reset.json()["code"] == 0

        exec_token = env.execution_var.set(
            SimpleNamespace(application=env.application, active=True)
        )
        try:
            async with env.workloads.scope("member.auth"):
                reset_sms = await env.sms_code_mapper.select_last_by_mobile(
                    "13800138901", SmsSceneEnum.MEMBER_RESET_PASSWORD.code
                )
        finally:
            env.execution_var.reset(exec_token)
        assert reset_sms is not None
        assert len(reset_sms.code_digest) == 64
        reset_sms_code = env.sms_producer.send_sms_message.await_args.args[0].template_params[
            "code"
        ]

        r_reset = await client.put(
            "/app-api/member/user/reset-password",
            headers=origin_headers,
            json={
                "mobile": "13800138901",
                "password": "NewResetPass#2026",
                "code": reset_sms_code,
            },
        )
        exercised.add(("PUT", "/app-api/member/user/reset-password"))
        _assert_not_unauthorized_resource(r_reset, "PUT /user/reset-password")
        assert r_reset.status_code == 200 and r_reset.json()["code"] == 0

    assert len(discovered_public_routes) == 16
    assert exercised == discovered_public_routes, (
        f"未覆盖全部会员公开接口：遗漏={discovered_public_routes - exercised}"
    )


async def test_member_background_workloads_enforce_exact_table_permissions(public_workload_env):
    """验证积分过期、分群计算、会员认证和注销任务的实际工作负载表权限。"""
    env = public_workload_env
    exec_token = env.execution_var.set(SimpleNamespace(application=env.application, active=True))
    try:
        # 1. member.point.expire 在真实工作负载授权下正常清理到期积分
        async with env.workloads.scope("member.point.expire"):
            summary = await env.point_expire_job.execute(
                MemberPointExpireParameters(batch_size=10),
                JobContext(
                    job_id="10400000050001",
                    handler_key="member.point.expire",
                    request_id="req-wl-expire",
                    attempt=1,
                    trigger=JobTriggerKind.SCHEDULED,
                    scheduled_at=datetime(2026, 2, 1, 0, 0, 0, tzinfo=UTC),
                ),
            )
            assert "1" in summary and "50" in summary

        # 2. member.segment.calculate 正常计算分群，且不得读取已移除的多余表 member_profile_index
        async with env.workloads.scope("member.segment.calculate"):
            seg_summary = await env.segment_calculate_job.execute(
                MemberSegmentCalculateParameters(incremental=False),
                JobContext(
                    job_id="10400000050002",
                    handler_key="member.segment.calculate",
                    request_id="req-wl-segment",
                    attempt=1,
                    trigger=JobTriggerKind.SCHEDULED,
                    scheduled_at=datetime.now(UTC),
                ),
            )
            assert "1/1" in seg_summary
            with pytest.raises(DataPermissionException) as denied_profile:
                await env.member_profile_index_mapper.read(select(MemberProfileIndexDO))
            assert denied_profile.value.error_code is DataPermissionErrorCodes.DENIED

        # 3. member.auth 不允许访问未登记的 member_profile_index，证明表权限拦截真实生效
        async with env.workloads.scope("member.auth"):
            with pytest.raises(DataPermissionException) as denied_auth:
                await env.member_profile_index_mapper.read(select(MemberProfileIndexDO))
            assert denied_auth.value.error_code is DataPermissionErrorCodes.DENIED

        # 4. 注销任务可读取启用分群，在提交后清理成员缓存。
        async with env.workloads.scope("member.user.delete"):
            assert await env.segment_service.invalidate_all_enabled_segments() == 1
    finally:
        env.execution_var.reset(exec_token)


async def test_member_public_auth_rejects_non_anonymous_sms_validate_and_binds_social_under_workload(
    public_workload_env,
):
    """公开短信预校验拒绝登录态场景，登录附带社交绑定在真实 member.auth 工作负载下同步本地身份。"""
    env = public_workload_env
    origin_headers = {"Origin": "http://testserver"}
    async with AsyncClient(
        transport=ASGITransport(app=env.app), base_url="http://testserver"
    ) as client:
        for disallowed_scene in (
            SmsSceneEnum.MEMBER_UPDATE_MOBILE.code,
            SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code,
        ):
            blocked = await client.post(
                "/app-api/member/auth/validate-sms-code",
                headers=origin_headers,
                json={"mobile": "13800138901", "code": "123456", "scene": disallowed_scene},
            )
            assert blocked.status_code == 422

        r_redirect = await client.post(
            "/app-api/member/auth/social-auth-redirect",
            headers=origin_headers,
            params={
                "type": SocialTypeEnum.WECHAT_MP.code,
                "redirectUri": "https://app.example.com/social-cb",
            },
        )
        assert r_redirect.status_code == 200
        social_binding = r_redirect.cookies.get("member_social_binding")
        assert social_binding

        client.cookies.set("member_social_binding", social_binding)
        r_login_bind = await client.post(
            "/app-api/member/auth/login",
            headers=origin_headers,
            json={
                "mobile": "13800138901",
                "password": "MemberPass123!",
                "socialType": SocialTypeEnum.WECHAT_MP.code,
                "socialCode": "wx-bind-on-login",
                "socialState": env.social_state_value,
            },
        )
        client.cookies.clear()
        _assert_not_unauthorized_resource(r_login_bind, "POST /auth/login (with social bind)")
        assert r_login_bind.status_code == 200 and r_login_bind.json()["code"] == 0

    exec_token = env.execution_var.set(SimpleNamespace(application=env.application, active=True))
    try:
        async with env.workloads.scope("member.auth"):
            bound_identities = await env.member_identity_mapper.select_list(
                MemberIdentityDO.user_id == env.existing_member.id
            )
    finally:
        env.execution_var.reset(exec_token)
    assert any(
        item.identifier == f"{SocialTypeEnum.WECHAT_MP.code}:wx-openid-public-1"
        for item in bound_identities
    )


@pytest.mark.parametrize("login_path", ["login", "sms-login"])
async def test_expired_deletion_rejects_login_without_replacing_social_binding(
    public_workload_env, login_path
):
    """正确密码或短信码也不能在注销到期后替换已有第三方绑定或本地身份。"""
    env = public_workload_env
    member = env.existing_member
    social_type = SocialTypeEnum.WECHAT_MP.code
    account = {
        "mobile": member.mobile,
        "socialType": social_type,
        "socialState": env.social_state_value,
    }
    exec_token = env.execution_var.set(SimpleNamespace(application=env.application, active=True))
    try:
        async with AsyncClient(
            transport=ASGITransport(app=env.app),
            base_url="http://testserver",
            headers={"Origin": "http://testserver"},
            cookies={"member_social_binding": "test-binding"},
        ) as client:
            original = await client.post(
                "/app-api/member/auth/login",
                json={**account, "password": "MemberPass123!", "socialCode": "wx-original"},
            )
            assert original.json()["code"] == 0
            async with env.workloads.scope("member.auth"):
                (binding,) = await env.social_user_bind_mapper.select_list(
                    SocialUserBindDO.user_id == member.id
                )
                (identity,) = await env.member_identity_mapper.select_list(
                    MemberIdentityDO.user_id == member.id
                )
                assert identity.identifier == f"{social_type}:wx-openid-public-1"
                await env.member_auth_service.member_user_mapper.update_by_id(
                    MemberUserDO(
                        id=member.id,
                        deletion_requested_at=datetime.now(UTC).replace(tzinfo=None)
                        - timedelta(days=8),
                    )
                )

            request = {**account, "socialCode": "wx-rebind"}
            if login_path == "login":
                request["password"] = "MemberPass123!"
            else:
                sent = await client.post(
                    "/app-api/member/auth/send-sms-code",
                    json={"mobile": member.mobile, "scene": SmsSceneEnum.MEMBER_LOGIN.code},
                )
                assert sent.json()["code"] == 0
                request["code"] = env.sms_producer.send_sms_message.await_args.args[
                    0
                ].template_params["code"]
            refused = await client.post(
                f"/app-api/member/auth/{login_path}",
                headers={"terminal": "40"} if login_path == "sms-login" else {},
                json=request,
            )
            assert refused.json()["code"] == ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED.code
            assert "dushan_member_refresh" not in refused.cookies

        async with env.workloads.scope("member.auth"):
            bindings = await env.social_user_bind_mapper.select_list(
                SocialUserBindDO.user_id == member.id
            )
            identities = await env.member_identity_mapper.select_list(
                MemberIdentityDO.user_id == member.id
            )
            tokens = await env.oauth2_access_mapper.select_list(
                OAuth2AccessTokenDO.user_id == member.id
            )
            assert [(row.id, row.social_user_id) for row in bindings] == [
                (binding.id, binding.social_user_id)
            ]
            assert [(row.id, row.identifier) for row in identities] == [
                (identity.id, identity.identifier)
            ]
            assert len(tokens) == 1
    finally:
        env.execution_var.reset(exec_token)


@pytest.fixture
async def member_account_env(public_workload_env):
    env = public_workload_env
    token = env.execution_var.set(SimpleNamespace(application=env.application, active=True))
    try:
        yield env
    finally:
        env.execution_var.reset(token)


async def _request_member_deletion(env, monkeypatch):
    # 本夹具只配置登录和重置模板。仅替代注销验证码校验，实际提交申请并撤销令牌。
    with monkeypatch.context() as patch:
        patch.setattr(
            RequestContext,
            "current",
            lambda: SimpleNamespace(require_client_ip=lambda: "127.0.0.1"),
        )
        patch.setattr(env.member_user_service.sms_code_api, "use_sms_code", AsyncMock())
        await env.member_user_service.request_deletion(env.existing_member.id, "1234")


@pytest.mark.parametrize("change", ["reset", "mobile", "deletion"])
async def test_inflight_login_rechecks_credentials_before_issuing_tokens(
    member_account_env, monkeypatch, change
):
    """校验成功后暂停登录，另一事务提交变更后，旧凭据不能签发令牌或撤销新申请。"""
    env = member_account_env
    member = env.existing_member
    mobile = member.mobile
    password = "MemberPass123!"
    verified, resume = asyncio.Event(), asyncio.Event()
    issue = env.member_auth_service._create_token_after_login_success

    async def pause_before_issue(*args, **kwargs):
        verified.set()
        await resume.wait()
        return await issue(*args, **kwargs)

    async with AsyncClient(
        transport=ASGITransport(app=env.app),
        base_url="http://testserver",
        headers={"Origin": "http://testserver"},
    ) as client:
        login_path = "login"
        request = {"mobile": mobile, "password": password}
        if change in ("reset", "mobile"):
            scene = (
                SmsSceneEnum.MEMBER_RESET_PASSWORD
                if change == "reset"
                else SmsSceneEnum.MEMBER_LOGIN
            )
            sent = await client.post(
                "/app-api/member/auth/send-sms-code", json={"mobile": mobile, "scene": scene.code}
            )
            assert sent.json()["code"] == 0
            code = env.sms_producer.send_sms_message.await_args.args[0].template_params["code"]
            if change == "mobile":
                login_path = "sms-login"
                request = {"mobile": mobile, "code": code}

        with monkeypatch.context() as patch:
            patch.setattr(
                env.member_auth_service, "_create_token_after_login_success", pause_before_issue
            )
            async with asyncio.timeout(20), asyncio.TaskGroup() as tasks:
                pending = tasks.create_task(
                    client.post(
                        f"/app-api/member/auth/{login_path}",
                        headers={"terminal": "40"} if login_path == "sms-login" else {},
                        json=request,
                    )
                )
                await verified.wait()
                if change == "reset":
                    password = "NewResetPass#2026"
                    reset = await client.put(
                        "/app-api/member/user/reset-password",
                        json={"mobile": mobile, "password": password, "code": code},
                    )
                    assert reset.json()["code"] == 0
                else:
                    async with env.workloads.scope("member.auth"):
                        if change == "mobile":
                            mobile = "13800138903"
                            await env.member_user_service.update_user(
                                MemberUserUpdateReqVO(id=str(member.id), mobile=mobile)
                            )
                        else:
                            await _request_member_deletion(env, monkeypatch)
                resume.set()

        refused = pending.result()
        assert refused.json()["code"] == ErrorCodeConstants.AUTH_LOGIN_BAD_CREDENTIALS.code
        assert "dushan_member_refresh" not in refused.cookies
        async with env.workloads.scope("member.auth"):
            assert not await env.oauth2_access_mapper.select_list(
                OAuth2AccessTokenDO.user_id == member.id
            )
            assert not await env.oauth2_refresh_mapper.select_list(
                OAuth2RefreshTokenDO.user_id == member.id
            )
            current = await env.member_auth_service.member_user_mapper.select_by_id(member.id)
            assert (current.deletion_requested_at is not None) == (change == "deletion")

        fresh = await client.post(
            "/app-api/member/auth/login", json={"mobile": mobile, "password": password}
        )
        assert fresh.json()["code"] == 0
        assert fresh.json()["data"]["userId"] == str(member.id)
        assert fresh.json()["data"]["deletionCancelled"] == (change == "deletion")


@pytest.mark.parametrize("change", ["deletion", "reset"])
async def test_sms_login_rechecks_credentials_after_code_consumption(
    member_account_env, monkeypatch, change
):
    """登录码已消费时提交注销或重置密码，旧请求不能借用变更后的凭据版本。"""
    env = member_account_env
    member = env.existing_member
    mobile, revision = member.mobile, member.credential_revision
    user_mapper = env.member_auth_service.member_user_mapper
    sms_api = env.member_auth_service.sms_code_api
    send_frequency = sms_api.sms_code_service.settings.send_frequency
    use_code = sms_api.use_sms_code
    consumed, resume = asyncio.Event(), asyncio.Event()

    async def pause_after_use(req):
        await use_code(req)
        if req.scene == SmsSceneEnum.MEMBER_LOGIN.code:
            consumed.set()
            await resume.wait()

    async def send_code(scene):
        sent = await client.post(
            "/app-api/member/auth/send-sms-code", json={"mobile": mobile, "scene": scene.code}
        )
        assert sent.json()["code"] == 0
        return env.sms_producer.send_sms_message.await_args.args[0].template_params["code"]

    async with AsyncClient(
        transport=ASGITransport(app=env.app),
        base_url="http://testserver",
        headers={"Origin": "http://testserver"},
    ) as client:
        code = await send_code(SmsSceneEnum.MEMBER_LOGIN)
        with monkeypatch.context() as patch:
            patch.setattr(sms_api, "use_sms_code", pause_after_use)
            async with asyncio.timeout(20), asyncio.TaskGroup() as tasks:
                pending = tasks.create_task(
                    client.post(
                        "/app-api/member/auth/sms-login",
                        headers={"terminal": "40"},
                        json={"mobile": mobile, "code": code},
                    )
                )
                await consumed.wait()
                async with env.workloads.scope("member.auth"):
                    used = await env.sms_code_mapper.select_last_by_mobile(
                        mobile, SmsSceneEnum.MEMBER_LOGIN.code
                    )
                    assert used.used is True
                    if change == "deletion":
                        await _request_member_deletion(env, monkeypatch)
                if change == "reset":
                    await asyncio.sleep(send_frequency)
                    reset_code = await send_code(SmsSceneEnum.MEMBER_RESET_PASSWORD)
                    reset = await client.put(
                        "/app-api/member/user/reset-password",
                        json={
                            "mobile": mobile,
                            "password": "NewResetPass#2026",
                            "code": reset_code,
                        },
                    )
                    assert reset.json()["code"] == 0
                async with env.workloads.scope("member.auth"):
                    changed = await user_mapper.select_by_id(member.id)
                    assert changed.credential_revision == revision + 1
                    requested_at = changed.deletion_requested_at
                    assert (requested_at is not None) == (change == "deletion")
                resume.set()

        refused = pending.result()
        assert refused.json()["code"] == ErrorCodeConstants.AUTH_LOGIN_BAD_CREDENTIALS.code
        assert refused.json()["data"] is None
        assert "dushan_member_refresh" not in refused.cookies
        async with env.workloads.scope("member.auth"):
            assert not await env.oauth2_access_mapper.select_list(
                OAuth2AccessTokenDO.user_id == member.id
            )
            assert not await env.oauth2_refresh_mapper.select_list(
                OAuth2RefreshTokenDO.user_id == member.id
            )
            current = await user_mapper.select_by_id(member.id)
            assert current.deletion_requested_at == requested_at

        await asyncio.sleep(send_frequency)
        fresh_code = await send_code(SmsSceneEnum.MEMBER_LOGIN)
        fresh = await client.post(
            "/app-api/member/auth/sms-login",
            headers={"terminal": "40"},
            json={"mobile": mobile, "code": fresh_code},
        )
        assert fresh.json()["code"] == 0
        assert fresh.json()["data"]["userId"] == str(member.id)
        assert fresh.json()["data"]["deletionCancelled"] == (change == "deletion")
        assert "dushan_member_refresh" in fresh.cookies
        async with env.workloads.scope("member.auth"):
            assert (await user_mapper.select_by_id(member.id)).deletion_requested_at is None


@pytest.mark.parametrize("new_mobile", [None, "13800138903"])
async def test_pending_deletion_keeps_original_mobile_for_sms_login(
    member_account_env, monkeypatch, new_mobile
):
    env = member_account_env
    member = env.existing_member
    user_id, mobile = str(member.id), member.mobile
    async with env.workloads.scope("member.auth"):
        await _request_member_deletion(env, monkeypatch)
        with pytest.raises(ServiceException) as refused:
            await env.member_user_service.update_user(
                MemberUserUpdateReqVO(id=user_id, mobile=new_mobile, nickname="不应保存")
            )
        assert refused.value.error_code is ErrorCodeConstants.USER_MOBILE_DELETION_PENDING
        current = await env.member_auth_service.member_user_mapper.select_by_mobile(mobile)
        assert current.id == member.id and current.nickname == "既有会员"
        assert current.deletion_requested_at is not None
        await env.member_user_service.update_user(
            MemberUserUpdateReqVO(id=user_id, nickname="新昵称")
        )
        await env.member_user_service.update_user(MemberUserUpdateReqVO(id=user_id, mobile=mobile))
        assert (await env.member_user_service.get_user(member.id)).nickname == "新昵称"

    async with AsyncClient(
        transport=ASGITransport(app=env.app),
        base_url="http://testserver",
        headers={"Origin": "http://testserver"},
    ) as client:
        sent = await client.post(
            "/app-api/member/auth/send-sms-code",
            json={"mobile": mobile, "scene": SmsSceneEnum.MEMBER_LOGIN.code},
        )
        assert sent.json()["code"] == 0
        code = env.sms_producer.send_sms_message.await_args.args[0].template_params["code"]
        response = await client.post(
            "/app-api/member/auth/sms-login",
            headers={"terminal": "40"},
            json={"mobile": mobile, "code": code},
        )
        assert response.json()["code"] == 0
        assert response.json()["data"]["userId"] == user_id
        assert response.json()["data"]["deletionCancelled"] is True


async def test_missing_deletion_template_invalidates_code_and_reports_failure(
    member_account_env, monkeypatch
):
    """仅配置登录、重置模板时，已登录会员的注销短信明确未投递，不能返回成功位数。"""
    env = member_account_env
    member = env.existing_member
    scene = SmsSceneEnum.MEMBER_DELETE_ACCOUNT.code
    monkeypatch.setattr(
        RequestContext, "current", lambda: SimpleNamespace(require_client_ip=lambda: "127.0.0.1")
    )
    async with env.workloads.scope("member.auth"):
        with pytest.raises(ServiceException) as refused:
            await env.member_auth_service.send_member_sms_code(
                member.id, AppAuthMemberSmsSendReqVO(scene=scene)
            )
        assert refused.value.error_code is GlobalErrorCodeConstants.SERVICE_UNAVAILABLE
        env.sms_producer.send_sms_message.assert_not_awaited()
        row = await env.sms_code_mapper.select_last_by_mobile(member.mobile, scene)
        assert row.invalidated and not row.used

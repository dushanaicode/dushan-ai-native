"""G1-13 回归：短信、社交、扫码登录签发会话前统一校验 must_change_password。"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from starlette.requests import HTTPConnection

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import ServiceException
from framework.starter_security.public import LoginSession, SecurityRealm
from framework.starter_web.public import RequestContext
from module_system.api.oauth2.dto.oauth2_access_token_resp_dto import OAuth2AccessTokenRespDTO
from module_system.api.social.dto.social_user_resp_dto import SocialUserRespDTO
from module_system.config.qr_login_settings import QrLoginSettings
from module_system.controller.admin.auth.vo.auth.auth_sms_login_req_vo import AuthSmsLoginReqVO
from module_system.controller.admin.auth.vo.auth.auth_social_login_req_vo import (
    AuthSocialLoginReqVO,
)
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.auth.qr_login_status_enum import QrLoginStatusEnum
from module_system.service.auth.auth_admin_auth_service_impl import AuthAdminAuthServiceImpl
from module_system.service.auth.bo.qr_login_state_bo import QrLoginStateBO
from module_system.service.auth.qr_login_service_impl import QrLoginServiceImpl

pytestmark = pytest.mark.unit


def _make_auth_service(must_change_password: bool):
    user = SimpleNamespace(
        id=10,
        username="fixture",
        mobile="13800138000",
        status=StatusEnum.ENABLE.code,
        must_change_password=must_change_password,
    )
    issued = OAuth2AccessTokenRespDTO(
        user_id=user.id,
        user_type=UserTypeEnum.ADMIN.code,
        client_id="default",
        access_token="access-token",
        refresh_token="refresh-token",
        scopes=["user.read"],
        expires_time=datetime.now(timezone.utc) + timedelta(minutes=30),
        refresh_expires_time=datetime.now(timezone.utc) + timedelta(days=30),
    )
    service = AuthAdminAuthServiceImpl()
    service.settings = SimpleNamespace(default_client_id="default")
    service.sms_code_service = SimpleNamespace(use_sms_code=AsyncMock())
    service.social_user_service = SimpleNamespace(
        get_social_user_by_code=AsyncMock(
            return_value=SocialUserRespDTO(openid="openid-1", user_id=user.id)
        )
    )
    service.authentication = SimpleNamespace(
        user_by_mobile=AsyncMock(return_value=user),
        user_by_id=AsyncMock(return_value=user),
    )
    service.oauth2_client_service = SimpleNamespace(
        validate_client=AsyncMock(return_value=SimpleNamespace(scopes=["user.read"]))
    )
    service.oauth2_token_service = SimpleNamespace(
        create_access_token=AsyncMock(return_value=issued)
    )
    service._create_login_log = AsyncMock()
    return service, user


def _make_session(user_id: int) -> LoginSession:
    return LoginSession(
        application_id="admin",
        domain="admin",
        token_digest="a" * 64,
        session_id="sess-1",
        family_id="fam-1",
        account_id=str(user_id),
        realm=SecurityRealm.ACCOUNT,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        revoked=False,
        account_enabled=True,
        credential_revision=1,
        current_credential_revision=1,
        authorization_revision="1:1",
        scopes=frozenset({"user.read"}),
    )


@pytest.mark.parametrize("must_change", [True, False])
async def test_sms_login_checks_must_change_password_before_issuing_session(must_change):
    service, _ = _make_auth_service(must_change)
    req = AuthSmsLoginReqVO(mobile="13800138000", code="123456")
    with RequestContext.bind(HTTPConnection({"type": "http", "headers": []}), "sms", "192.0.2.1"):
        if must_change:
            with pytest.raises(ServiceException) as caught:
                await service.sms_login(req)
            assert caught.value.error_code is ErrorCodeConstants.AUTH_PASSWORD_CHANGE_REQUIRED
            service.oauth2_token_service.create_access_token.assert_not_awaited()
            service._create_login_log.assert_not_awaited()
        else:
            resp = await service.sms_login(req)
            assert resp.access_token == "access-token"
            service.oauth2_token_service.create_access_token.assert_awaited_once()


@pytest.mark.parametrize("must_change", [True, False])
async def test_social_login_checks_must_change_password_before_issuing_session(must_change):
    service, _ = _make_auth_service(must_change)
    req = AuthSocialLoginReqVO(type=10, code="oauth-code", state="oauth-state")
    if must_change:
        with pytest.raises(ServiceException) as caught:
            await service.social_login(req)
        assert caught.value.error_code is ErrorCodeConstants.AUTH_PASSWORD_CHANGE_REQUIRED
        service.oauth2_token_service.create_access_token.assert_not_awaited()
        service._create_login_log.assert_not_awaited()
    else:
        resp = await service.social_login(req)
        assert resp.access_token == "access-token"
        service.oauth2_token_service.create_access_token.assert_awaited_once()


@pytest.mark.parametrize("must_change", [True, False])
async def test_qr_login_and_consume_check_must_change_password_before_issuing_session(must_change):
    auth, user = _make_auth_service(must_change)
    approver = _make_session(user.id)
    state = QrLoginStateBO(
        status=QrLoginStatusEnum.APPROVED,
        binding_digest=QrLoginServiceImpl.digest("b" * 43),
        origin="https://admin.example.com",
        code="123456",
        browser="Chrome · Windows",
        ip="192.0.2.1",
        expires_at=int((datetime.now(timezone.utc) + timedelta(minutes=2)).timestamp() * 1000),
        approver=approver,
    )
    qr = QrLoginServiceImpl()
    qr.security_settings = SimpleNamespace(default_domain="admin")
    qr.settings = QrLoginSettings(enabled=True, expire_seconds=120)
    qr.cache = SimpleNamespace(
        eval_atomic=AsyncMock(side_effect=[state.model_dump_json(), "ok"]),
    )

    async def run_session_reference(identity, policy, callback):
        assert policy.realm is SecurityRealm.ACCOUNT and policy.domain == "admin"
        return await callback(identity)

    qr.security = SimpleNamespace(run_session_reference=run_session_reference)
    qr.auth = auth

    with RequestContext.bind(HTTPConnection({"type": "http", "headers": []}), "qr", "192.0.2.1"):
        if must_change:
            with pytest.raises(ServiceException) as caught:
                await qr.consume("t" * 43, "b" * 43, "https://admin.example.com")
            assert caught.value.error_code is ErrorCodeConstants.AUTH_PASSWORD_CHANGE_REQUIRED
            auth.oauth2_token_service.create_access_token.assert_not_awaited()
            auth._create_login_log.assert_not_awaited()
        else:
            resp = await qr.consume("t" * 43, "b" * 43, "https://admin.example.com")
            assert resp.access_token == "access-token"
            auth.oauth2_token_service.create_access_token.assert_awaited_once()

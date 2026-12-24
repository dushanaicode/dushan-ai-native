"""G1-05 回归：纯刷新 Cookie 退出撤销整族会话，OAuth2 撤销过期访问令牌时按摘要整族撤销。"""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import Request, Response

from framework.common.enums import UserTypeEnum
from framework.starter_security.public import OpaqueToken, SecurityErrorCodes, SecurityException
from module_system.controller.admin.auth.auth_controller import AuthController
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
from module_system.definitions.enums.logger.login_log_type_enum import LoginLogTypeEnum
from module_system.service.auth.auth_admin_auth_service_impl import AuthAdminAuthServiceImpl
from module_system.service.oauth2.oauth2_grant_service_impl import OAuth2GrantServiceImpl
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl

pytestmark = pytest.mark.unit


def _make_workloads():
    entered = []

    @asynccontextmanager
    async def scope(name):
        entered.append(name)
        yield

    return SimpleNamespace(scope=scope, entered=entered)


async def test_cookie_only_logout_revokes_session_family_by_refresh_cookie():
    refresh_secret = OpaqueToken.generate()
    settings = SimpleNamespace(
        refresh_cookie_name="system_refresh",
        refresh_cookie_secure=False,
        allowed_origins=("https://admin.example.com",),
    )
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin-api/system/auth/logout",
            "headers": [
                (b"origin", b"https://admin.example.com"),
                (b"cookie", f"system_refresh={refresh_secret}".encode()),
            ],
        }
    )
    response = Response()
    auth = SimpleNamespace(logout=AsyncMock(), logout_by_refresh_token=AsyncMock())

    result = await AuthController.logout(
        request=request,
        response=response,
        auth=auth,
        settings=settings,
        credentials=None,
    )
    assert result.code == 0 and result.data is True
    auth.logout.assert_not_awaited()
    auth.logout_by_refresh_token.assert_awaited_once_with(
        refresh_secret, LoginLogTypeEnum.LOGOUT_SELF.code
    )
    assert 'system_refresh=""' in response.headers["set-cookie"]


async def test_logout_by_refresh_token_revokes_family_and_logs():
    refresh_secret = OpaqueToken.generate()
    refresh_row = OAuth2RefreshTokenDO(
        id=11,
        token_digest=OpaqueToken.digest(refresh_secret),
        user_id=1001,
        user_type=UserTypeEnum.ADMIN.code,
        client_id="default",
        family_id="family-cookie-1",
        credential_revision=1,
        revoked=False,
        expires_time=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=30),
        application_id="admin",
        domain="admin",
    )

    tokens = OAuth2TokenServiceImpl()
    tokens.refresh_tokens = SimpleNamespace(select_by_digest=AsyncMock(return_value=refresh_row))
    tokens._revoke_family = AsyncMock()
    tokens.remove_refresh_token = unwrap(OAuth2TokenServiceImpl.remove_refresh_token).__get__(
        tokens
    )
    tokens.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin",)
    )

    auth = AuthAdminAuthServiceImpl()
    auth.security_settings = tokens.settings
    auth.oauth2_token_service = tokens
    auth.workloads = _make_workloads()
    auth._create_logout_log = AsyncMock()

    await auth.logout_by_refresh_token(refresh_secret, LoginLogTypeEnum.LOGOUT_SELF.code)

    assert auth.workloads.entered == ["system.auth.revoke"]
    tokens.refresh_tokens.select_by_digest.assert_awaited_once_with(
        OpaqueToken.digest(refresh_secret)
    )
    tokens._revoke_family.assert_awaited_once_with("family-cookie-1")
    auth._create_logout_log.assert_awaited_once_with(
        1001, UserTypeEnum.ADMIN.code, LoginLogTypeEnum.LOGOUT_SELF.code
    )


async def test_logout_by_refresh_token_ignores_unknown_or_malformed_cookie():
    auth = AuthAdminAuthServiceImpl()
    auth.security_settings = SimpleNamespace(default_domain="admin")
    auth.oauth2_token_service = SimpleNamespace(remove_refresh_token=AsyncMock(return_value=None))
    auth.workloads = _make_workloads()
    auth._create_logout_log = AsyncMock()

    unknown = OpaqueToken.generate()
    await auth.logout_by_refresh_token(unknown, LoginLogTypeEnum.LOGOUT_SELF.code)
    await auth.logout_by_refresh_token("short-malformed", LoginLogTypeEnum.LOGOUT_SELF.code)
    assert auth.workloads.entered == ["system.auth.revoke"]
    auth.oauth2_token_service.remove_refresh_token.assert_awaited_once_with(unknown, domain="admin")
    auth._create_logout_log.assert_not_awaited()


@pytest.mark.parametrize(
    "application_id, domain", [("other", "admin"), ("admin", "unknown"), ("admin", "unsupported")]
)
async def test_revoke_session_rejects_inconsistent_identity_before_lookup(
    monkeypatch, application_id, domain
):
    from framework.starter_database.query.authentication_reader import AuthenticationReader

    tokens = OAuth2TokenServiceImpl()
    tokens.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin", "member", "unsupported")
    )
    tokens.workloads = _make_workloads()
    tokens._revoke_family = AsyncMock()
    lookup = AsyncMock()
    monkeypatch.setattr(AuthenticationReader, "token_exists", lookup)
    session = SimpleNamespace(application_id=application_id, domain=domain)
    with pytest.raises(SecurityException) as error:
        await tokens.revoke_session(session)
    assert error.value.error_code is SecurityErrorCodes.INVALID
    lookup.assert_not_awaited()
    assert tokens.workloads.entered == []
    tokens._revoke_family.assert_not_awaited()


async def test_oauth2_revoke_expired_access_token_finds_by_digest_verifies_client_and_revokes_family():
    expired_secret = OpaqueToken.generate()
    digest = OpaqueToken.digest(expired_secret)
    facts = {column.key: None for column in OAuth2AccessTokenDO.__table__.c}
    facts.update(
        id=21,
        token_digest=digest,
        refresh_token_id=11,
        user_id=1001,
        user_type=UserTypeEnum.ADMIN.code,
        client_id="client-a",
        family_id="family-expired-1",
        credential_revision=1,
        revoked=False,
        expires_time=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2),
        application_id="admin",
        domain="admin",
    )
    expired_row = OAuth2AccessTokenDO(**facts)
    session_facts = {
        **facts,
        "account_status": 1,
        "current_user_credential_revision": 1,
        "user_authorization_revision": 1,
        "account_dept_id": None,
        "client_record_id": 1,
        "client_status": 1,
        "client_user_type": UserTypeEnum.ADMIN.code,
        "current_client_credential_revision": 1,
        "global_revision": 1,
    }

    tokens = OAuth2TokenServiceImpl()
    tokens.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin",)
    )
    tokens.authentication = SimpleNamespace(session_facts=AsyncMock(return_value=session_facts))
    tokens.access_tokens = SimpleNamespace(select_by_digest=AsyncMock(return_value=expired_row))
    tokens._revoke_family = AsyncMock()
    tokens.remove_access_token = unwrap(OAuth2TokenServiceImpl.remove_access_token).__get__(tokens)

    grants = OAuth2GrantServiceImpl()
    grants.oauth2_token_service = tokens
    grants.workloads = _make_workloads()
    grants.security_settings = tokens.settings

    # 非法格式与 client_id 不匹配时不撤销
    assert await grants.revoke_token("client-a", "bad") is False
    assert await grants.revoke_token("client-b", expired_secret) is False
    tokens._revoke_family.assert_not_awaited()
    assert grants.workloads.entered == []

    # client_id 匹配时，即使访问令牌已过期仍按当前域整族撤销
    assert await grants.revoke_token("client-a", expired_secret) is True
    assert grants.workloads.entered == ["system.auth.revoke"]
    tokens.access_tokens.select_by_digest.assert_awaited_once_with(digest)
    tokens._revoke_family.assert_awaited_once_with("family-expired-1")

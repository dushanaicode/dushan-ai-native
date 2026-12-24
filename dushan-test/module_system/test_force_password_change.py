"""强制改密使用真实服务与内存持久化，仅替换外部资源和密码计算。"""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session
from starlette.requests import HTTPConnection

from fixtures.config_factory import ConfigFactory
from framework.common.enums import UserTypeEnum
from framework.common.exception import ServiceException
from framework.starter_security.public import OpaqueToken, SecurityErrorCodes, SecurityException
from framework.starter_web.public import RequestContext
from module_system.api.oauth2.dto.oauth2_access_token_resp_dto import OAuth2AccessTokenRespDTO
from module_system.config.login_lock_settings import LoginLockSettings
from module_system.config.password_policy_settings import PasswordPolicySettings
from module_system.controller.admin.auth.vo.auth.auth_login_req_vo import AuthLoginReqVO
from module_system.controller.admin.auth.vo.auth.auth_reset_password_req_vo import (
    AuthResetPasswordReqVO,
)
from module_system.controller.admin.user.vo.profile.user_profile_update_password_req_vo import (
    UserProfileUpdatePasswordReqVO,
)
from module_system.controller.admin.user.vo.user.user_create_req_vo import UserCreateReqVO
from module_system.controller.admin.user.vo.user.user_import_excel_vo import UserImportExcelVO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.logger.logger_login_result_enum import LoggerLoginResultEnum
from module_system.service.auth.auth_admin_auth_service_impl import AuthAdminAuthServiceImpl
from module_system.service.auth.bo.email_reset_state_bo import EmailResetStateBO
from module_system.service.auth.password_policy_service_impl import PasswordPolicyServiceImpl
from module_system.service.oauth2.oauth2_grant_service_impl import OAuth2GrantServiceImpl
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl
from module_system.service.user.admin_user_service_impl import AdminUserServiceImpl

pytestmark = pytest.mark.unit
OLD_PASSWORD = "Existing123!"
NEW_PASSWORD = "Changed456!"


@pytest.fixture
def state():
    values = ConfigFactory.values()["config"]["models"]
    settings = SimpleNamespace(default_password=SecretStr("dushan123"), default_client_id="default")
    policy_settings = PasswordPolicySettings(**values["password_policy"])
    encoder = SimpleNamespace(
        hash=AsyncMock(side_effect=lambda password: "encoded:" + password),
        verify=AsyncMock(side_effect=lambda password, encoded: encoded == "encoded:" + password),
        is_valid_hash=lambda encoded: encoded.startswith("encoded:"),
    )
    engine = create_engine("sqlite+pysqlite:///:memory:")
    try:
        AdminUserDO.__table__.create(engine)
        with Session(engine) as session:
            user = AdminUserDO(
                id=10,
                username="fixture",
                password="encoded:" + OLD_PASSWORD,
                status=1,
                must_change_password=True,
                credential_revision=7,
                create_time=datetime(2026, 10, 17),
                update_time=datetime(2026, 10, 17),
            )
            session.add(user)
            session.commit()

            def read_user():
                row = (
                    session.execute(select(AdminUserDO.__table__).where(AdminUserDO.id == user.id))
                    .mappings()
                    .one()
                )
                return AdminUserDO(**row)

            async def update_user(changes, condition):
                session.execute(update(AdminUserDO).where(condition).values(**changes))
                session.commit()

            async def insert_user(entity):
                entity.create_time = entity.update_time = datetime(2026, 10, 17)
                session.add(entity)
                session.commit()

            users = AdminUserServiceImpl()
            users.settings = settings
            users.password_policy_settings = policy_settings
            users.password_policy = PasswordPolicyServiceImpl(policy_settings, settings)
            users.password_encoder = encoder
            users.user_mapper = SimpleNamespace(
                select_by_id=AsyncMock(
                    side_effect=lambda user_id: session.get(AdminUserDO, user_id)
                ),
                select_by_username=AsyncMock(return_value=None),
                select_count=AsyncMock(return_value=1),
                update_by_condition=AsyncMock(side_effect=update_user),
                insert=AsyncMock(side_effect=insert_user),
            )
            users._validate_user_for_create_or_update = AsyncMock()
            users.revisions = SimpleNamespace(advance=AsyncMock())
            users.permission_cache = SimpleNamespace(invalidate_user_caches=AsyncMock())
            users.security_settings = SimpleNamespace(bizlog_enabled=False)
            users.access_policy = SimpleNamespace(protect_owner_account=Mock())
            users.change_password = unwrap(AdminUserServiceImpl.change_password).__get__(users)

            authentication = SimpleNamespace(
                user_by_username=AsyncMock(side_effect=lambda username: read_user()),
                user_by_id=AsyncMock(side_effect=lambda user_id: read_user()),
                user_by_mobile=AsyncMock(side_effect=lambda mobile: read_user()),
            )
            client = SimpleNamespace(user_type=UserTypeEnum.ADMIN.code, scopes=[])
            clients = SimpleNamespace(validate_client=AsyncMock(return_value=client))
            tokens = OAuth2TokenServiceImpl()
            tokens.clients = clients
            tokens.authentication = authentication
            tokens._issue = AsyncMock(
                return_value=OAuth2AccessTokenRespDTO(
                    user_id=user.id,
                    user_type=UserTypeEnum.ADMIN.code,
                    client_id="default",
                    access_token="new-access",
                    refresh_token="new-refresh",
                    scopes=[],
                    expires_time=datetime.now() + timedelta(hours=1),
                    refresh_expires_time=datetime.now() + timedelta(days=1),
                )
            )
            tokens.create_access_token = AsyncMock(
                wraps=unwrap(OAuth2TokenServiceImpl.create_access_token).__get__(tokens)
            )

            auth = AuthAdminAuthServiceImpl()
            auth.settings = settings
            auth.security_settings = SimpleNamespace(default_domain="admin")
            auth.user_service = users
            auth.authentication = authentication
            auth.passwords = encoder
            auth._dummy_password_hash = "encoded:dummy"
            auth.login_lock_settings = LoginLockSettings(**values["login_lock"])
            auth.login_locks = SimpleNamespace(
                remaining_seconds=AsyncMock(return_value=0),
                record_failure=AsyncMock(return_value=0),
                record_success=AsyncMock(return_value=0),
            )
            auth.captcha_service = SimpleNamespace(verification=AsyncMock(return_value=True))
            auth._create_login_log = AsyncMock()
            auth.social_user_service = SimpleNamespace(bind_social_user=AsyncMock())
            auth.oauth2_client_service = clients
            auth.oauth2_token_service = tokens
            yield SimpleNamespace(
                auth=auth, users=users, user=user, session=session, tokens=tokens, encoder=encoder
            )
    finally:
        engine.dispose()


def login_request(new_password=None):
    return AuthLoginReqVO(username="fixture", password=OLD_PASSWORD, newPassword=new_password)


async def test_missing_new_password_blocks_token_success_log_and_social_binding(state):
    request = login_request().model_copy(
        update={"social_type": 10, "social_code": "code", "social_state": "state"}
    )
    with pytest.raises(ServiceException) as error:
        await state.auth.login(request)
    assert error.value.error_code is ErrorCodeConstants.AUTH_PASSWORD_CHANGE_REQUIRED
    state.tokens.create_access_token.assert_not_awaited()
    state.auth._create_login_log.assert_not_awaited()
    state.auth.social_user_service.bind_social_user.assert_not_awaited()
    state.users.user_mapper.update_by_condition.assert_not_awaited()
    assert state.user.must_change_password is True


@pytest.mark.parametrize("default_password", [SecretStr("dushan123"), None])
async def test_login_changes_password_and_issues_token_at_new_revision(state, default_password):
    state.auth.settings.default_password = default_password
    response = await state.auth.login(login_request(NEW_PASSWORD))
    assert response.access_token == "new-access"
    assert state.user.password == "encoded:" + NEW_PASSWORD
    assert state.user.must_change_password is False
    assert state.user.credential_revision == 8
    assert state.tokens._issue.await_args.args[4] == 8
    state.encoder.hash.assert_awaited_once_with(NEW_PASSWORD)
    assert state.auth._create_login_log.await_args.args[-1] == LoggerLoginResultEnum.SUCCESS.code
    state.auth.authentication.user_by_id.assert_awaited_once_with(state.user.id)


async def test_previous_session_is_invalid_after_forced_password_change(state):
    previous_revision = state.user.credential_revision
    await state.auth.login(login_request(NEW_PASSWORD))
    state.tokens.settings = SimpleNamespace(
        application_id="admin", default_domain="admin", domains=("admin",)
    )
    state.tokens.resolve_session = AsyncMock(
        return_value=SimpleNamespace(
            revoked=False,
            account_enabled=True,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            credential_revision=previous_revision,
            current_credential_revision=state.user.credential_revision,
        )
    )
    with pytest.raises(SecurityException) as error:
        await state.tokens._validated(OpaqueToken.generate(), domain="admin")
    assert error.value.error_code is SecurityErrorCodes.CREDENTIALS


@pytest.mark.parametrize(
    "password,code",
    [
        (OLD_PASSWORD, ErrorCodeConstants.USER_PASSWORD_SAME_AS_OLD),
        ("dushan123", ErrorCodeConstants.USER_PASSWORD_SAME_AS_DEFAULT),
        ("short", ErrorCodeConstants.USER_PASSWORD_TOO_SHORT),
        ("password", ErrorCodeConstants.USER_PASSWORD_TOO_WEAK),
    ],
)
async def test_rejected_password_keeps_credentials_and_marker(state, password, code):
    with pytest.raises(ServiceException) as error:
        await state.auth.login(login_request(password))
    assert error.value.error_code is code
    assert state.user.password == "encoded:" + OLD_PASSWORD
    assert state.user.must_change_password is True
    assert state.user.credential_revision == 7
    state.encoder.hash.assert_not_awaited()
    state.tokens.create_access_token.assert_not_awaited()
    state.auth._create_login_log.assert_not_awaited()


async def test_unmarked_user_ignores_new_password_without_policy_validation(state):
    state.user.must_change_password = False
    state.session.commit()
    await state.auth.login(login_request("short"))
    assert state.user.password == "encoded:" + OLD_PASSWORD
    assert state.user.credential_revision == 7
    assert state.tokens._issue.await_args.args[4] == 7
    state.encoder.hash.assert_not_awaited()


@pytest.mark.parametrize("marked", [True, False])
async def test_oauth_password_grant_requires_web_password_change(state, marked):
    state.user.must_change_password = marked
    state.session.commit()
    grants = OAuth2GrantServiceImpl()
    grants.oauth2_admin_auth_service = state.auth
    grants.oauth2_client_service = state.auth.oauth2_client_service
    grants.oauth2_token_service = state.tokens
    call = grants.grant_password("fixture", OLD_PASSWORD, "default", [], UserTypeEnum.ADMIN.code)
    if marked:
        with pytest.raises(ServiceException) as error:
            await call
        assert error.value.error_code is ErrorCodeConstants.AUTH_PASSWORD_CHANGE_REQUIRED
        state.tokens.create_access_token.assert_not_awaited()
    else:
        await call
        assert state.tokens._issue.await_args.args[4] == 7


@pytest.mark.parametrize("new_password", [None, NEW_PASSWORD])
async def test_locked_account_is_rejected_before_password_change(state, new_password):
    state.auth.login_locks.remaining_seconds.return_value = 900
    with pytest.raises(ServiceException) as error:
        await state.auth.login(login_request(new_password))
    assert error.value.error_code is ErrorCodeConstants.AUTH_LOGIN_LOCKED
    state.auth.captcha_service.verification.assert_awaited_once()
    state.auth.authentication.user_by_username.assert_not_awaited()
    state.encoder.verify.assert_not_awaited()
    state.encoder.hash.assert_not_awaited()
    state.tokens.create_access_token.assert_not_awaited()
    assert (
        state.auth._create_login_log.await_args.args[-1] == LoggerLoginResultEnum.USER_LOCKED.code
    )
    assert state.user.must_change_password is True


@pytest.mark.parametrize("captcha_valid", [False, True])
async def test_captcha_and_current_password_are_required_before_change(state, captcha_valid):
    state.auth.captcha_service.verification.return_value = captcha_valid
    request = login_request(NEW_PASSWORD).model_copy(update={"password": "incorrect"})
    with pytest.raises(ServiceException) as error:
        await state.auth.login(request)
    assert error.value.error_code is (
        ErrorCodeConstants.AUTH_LOGIN_BAD_CREDENTIALS
        if captcha_valid
        else ErrorCodeConstants.AUTH_LOGIN_CAPTCHA_CODE_ERROR
    )
    if not captcha_valid:
        state.auth.login_locks.remaining_seconds.assert_not_awaited()
        state.auth.authentication.user_by_username.assert_not_awaited()
    else:
        state.auth.login_locks.record_failure.assert_awaited_once_with("admin:fixture")
    state.encoder.hash.assert_not_awaited()
    state.tokens.create_access_token.assert_not_awaited()
    assert state.user.must_change_password is True
    assert state.user.credential_revision == 7


@pytest.mark.parametrize("entry", ["import", "admin_create", "admin_reset"])
@pytest.mark.parametrize("enabled", [True, False])
async def test_marking_switches_are_independent(state, entry, enabled):
    state.users.password_policy_settings = state.users.password_policy_settings.model_copy(
        update={
            "force_change_on_" + name: enabled if name == entry else not enabled
            for name in ("import", "admin_create", "admin_reset")
        }
    )
    if entry == "import":
        result = await unwrap(AdminUserServiceImpl.import_user_list)(
            state.users, [UserImportExcelVO(username="imported", nickname="导入用户")], False
        )
        assert result.create_usernames == ["imported"] and not result.failure_usernames
        user = state.users.user_mapper.insert.await_args.args[0]
    elif entry == "admin_create":
        user_id = await unwrap(AdminUserServiceImpl.create_user)(
            state.users, UserCreateReqVO(username="created", nickname="新增", password=NEW_PASSWORD)
        )
        user = state.session.get(AdminUserDO, user_id)
    else:
        state.user.must_change_password = not enabled
        state.session.commit()
        await unwrap(AdminUserServiceImpl.update_user_password)(state.users, 10, NEW_PASSWORD)
        user = state.user
        assert user.credential_revision == 8
    assert user.must_change_password is enabled


@pytest.mark.parametrize("entry", ["profile", "sms", "email"])
async def test_self_service_change_clears_marker_even_when_admin_reset_switch_is_on(state, entry):
    state.users.password_policy_settings = state.users.password_policy_settings.model_copy(
        update={"force_change_on_admin_reset": True}
    )
    if entry == "profile":
        await unwrap(AdminUserServiceImpl.update_user_password_by_vo)(
            state.users,
            10,
            UserProfileUpdatePasswordReqVO(old_password=OLD_PASSWORD, new_password=NEW_PASSWORD),
        )
    else:
        state.auth.permission_service = SimpleNamespace(require_user_writable=AsyncMock())

        @asynccontextmanager
        async def transaction():
            yield SimpleNamespace(
                scalars=AsyncMock(return_value=SimpleNamespace(one_or_none=lambda: state.user))
            )

        state.auth.database = SimpleNamespace(transaction=transaction)
    if entry == "sms":
        state.user.mobile = "13800138000"
        state.session.commit()
        state.auth.sms_code_service = SimpleNamespace(use_sms_code=AsyncMock())
        with RequestContext.bind(
            HTTPConnection({"type": "http", "headers": []}), "reset", "192.0.2.1"
        ):
            await unwrap(AuthAdminAuthServiceImpl._reset_sms_password)(
                state.auth,
                AuthResetPasswordReqVO(mobile="13800138000", code="123456", password=NEW_PASSWORD),
            )
        state.auth.sms_code_service.use_sms_code.assert_awaited_once()
        sms_use_dto = state.auth.sms_code_service.use_sms_code.await_args.args[0]
        assert sms_use_dto.user_id == state.user.id
        assert sms_use_dto.credential_revision == 7
    elif entry == "email":
        state.user.email = "fixture@example.com"
        state.session.commit()
        state.auth.settings.message_signing_key = SecretStr("test-message-key" * 3)
        state.auth.reset_settings = SimpleNamespace(max_attempts=5)
        state.auth.authentication.user_by_email = AsyncMock(return_value=state.user)
        identifier = state.auth._email_identifier(state.user.email)
        now = datetime.now(timezone.utc).timestamp()
        reset_state = EmailResetStateBO(
            code_digest=state.auth._email_code_digest(identifier, "123456"),
            user_id=state.user.id,
            credential_revision=state.user.credential_revision,
            issued_at=now,
            expires_at=now + 600,
            attempts=0,
            daily_count=1,
        )
        state.auth.cache = SimpleNamespace(
            get=AsyncMock(return_value=SimpleNamespace(hit=True, value=reset_state.model_dump())),
            set=AsyncMock(),
        )

        @asynccontextmanager
        async def lock(identifier):
            yield

        state.auth._email_reset_lock = lock
        await state.auth._reset_email_password(state.user.email, "123456", NEW_PASSWORD)
    assert state.user.must_change_password is False
    assert state.user.password == "encoded:" + NEW_PASSWORD
    assert state.user.credential_revision == 8


@pytest.mark.parametrize("password", [None, "a", "a" * 72, "汉" * 24])
def test_new_password_accepts_camel_alias_and_only_checks_byte_boundary(password):
    request = login_request(password)
    assert request.new_password == password
    assert request.model_dump(by_alias=True)["newPassword"] == password


@pytest.mark.parametrize("password", ["", "a" * 73, "汉" * 25])
def test_new_password_rejects_empty_or_over_72_utf8_bytes(password):
    with pytest.raises(ValidationError):
        login_request(password)


def test_force_change_configuration_defaults_and_required_fields():
    values = ConfigFactory.values()["config"]["models"]["password_policy"]
    settings = PasswordPolicySettings(**values)
    assert settings.force_change_on_import is True
    assert settings.force_change_on_admin_create is False
    assert settings.force_change_on_admin_reset is False
    for field in (
        "force_change_on_import",
        "force_change_on_admin_create",
        "force_change_on_admin_reset",
    ):
        assert PasswordPolicySettings.model_fields[field].is_required()
        with pytest.raises(ValidationError):
            PasswordPolicySettings(**{key: value for key, value in values.items() if key != field})

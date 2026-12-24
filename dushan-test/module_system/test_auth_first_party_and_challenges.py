from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from loguru import logger
from pydantic import SecretStr, ValidationError
from starlette.requests import HTTPConnection

from framework.common.enums import ApplicationEnvironmentEnum, StatusEnum, UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServerException,
    ServiceException,
)
from framework.common.exception.exceptions.remote_service_exception import RemoteServiceException
from framework.common.exception.exceptions.third_party_exception import ThirdPartyException
from framework.starter_database.public import AfterCommitException, DatabaseException
from framework.starter_mq.public import MessageResultUnknown, MQErrorCodes, MQException
from framework.starter_security.public import (
    LoginSession,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
)
from framework.starter_web.public import RequestContext
from module_system.api.auth.auth_security_api_impl import AuthSecurityApiImpl
from module_system.api.oauth2.dto.oauth2_access_token_resp_dto import OAuth2AccessTokenRespDTO
from module_system.config.login_lock_settings import LoginLockSettings
from module_system.controller.admin.auth.auth_controller import AuthController
from module_system.controller.admin.auth.vo.auth.auth_bind_mobile_req_vo import AuthBindMobileReqVO
from module_system.controller.admin.auth.vo.auth.auth_bind_mobile_sms_send_req_vo import (
    AuthBindMobileSmsSendReqVO,
)
from module_system.controller.admin.auth.vo.auth.auth_login_req_vo import AuthLoginReqVO
from module_system.controller.admin.auth.vo.auth.auth_recovery_send_req_vo import (
    AuthRecoverySendReqVO,
)
from module_system.controller.admin.auth.vo.auth.auth_register_req_vo import AuthRegisterReqVO
from module_system.controller.admin.auth.vo.auth.auth_reset_password_req_vo import (
    AuthResetPasswordReqVO,
)
from module_system.controller.admin.auth.vo.auth.auth_sms_login_req_vo import AuthSmsLoginReqVO
from module_system.controller.admin.auth.vo.auth.auth_sms_send_req_vo import AuthSmsSendReqVO
from module_system.controller.admin.auth.vo.auth.auth_social_login_req_vo import (
    AuthSocialLoginReqVO,
)
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.logger.login_log_type_enum import LoginLogTypeEnum
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.service.auth.auth_admin_auth_service_impl import AuthAdminAuthServiceImpl
from module_system.service.auth.bo.email_reset_state_bo import EmailResetStateBO
from module_system.service.sms.sms_code_service_impl import SmsCodeServiceImpl

pytestmark = pytest.mark.unit


def _after_commit_with_cause(cause: BaseException) -> AfterCommitException:
    error = AfterCommitException()
    error.__cause__ = cause
    return error


def _request_context(ip: str = "192.0.2.1"):
    return RequestContext.bind(HTTPConnection({"type": "http", "headers": []}), "trace-auth", ip)


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (AuthLoginReqVO, {"username": "alice", "password": "Password1!", "clientId": "other"}),
        (AuthLoginReqVO, {"username": "alice", "password": "Password1!", "client_id": "other"}),
        (AuthSmsLoginReqVO, {"mobile": "13800138000", "code": "123456", "clientId": "other"}),
        (
            AuthSocialLoginReqVO,
            {"type": 10, "code": "abc", "state": "xyz", "clientId": "other"},
        ),
        (
            AuthRegisterReqVO,
            {
                "username": "alice",
                "nickname": "爱丽丝",
                "password": "Password1!",
                "clientId": "other",
            },
        ),
    ],
)
def test_login_and_register_vos_reject_caller_supplied_client_id(model, payload):
    """四路普通登录及注册入口禁止外部指定 OAuth2 客户端编号。"""
    with pytest.raises(ValidationError):
        model.model_validate(payload)


async def test_first_party_token_issuance_locks_default_client_and_enforces_scopes():
    """登录签发固定使用第一方客户端与服务侧允许范围；扫码保留更窄显式范围并拒绝越界范围。"""
    now = datetime.now(timezone.utc)
    issued = OAuth2AccessTokenRespDTO(
        user_id=7,
        user_type=UserTypeEnum.ADMIN.code,
        client_id="default",
        access_token="access-1",
        refresh_token="refresh-1",
        scopes=["user.read", "user.write"],
        expires_time=now + timedelta(minutes=30),
        refresh_expires_time=now + timedelta(days=30),
    )

    service = AuthAdminAuthServiceImpl()
    service.settings = SimpleNamespace(default_client_id="default")
    client_dto = SimpleNamespace(
        client_id="default",
        status=StatusEnum.ENABLE.code,
        user_type=UserTypeEnum.ADMIN.code,
        scopes=["user.read", "user.write"],
    )

    async def validate_client(client_id: str, scopes=None):
        assert client_id == "default"
        if scopes and not set(scopes).issubset(client_dto.scopes):
            raise ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_SCOPE_OVER)
        return client_dto

    service.oauth2_client_service = SimpleNamespace(
        validate_client=AsyncMock(side_effect=validate_client)
    )
    service.oauth2_token_service = SimpleNamespace(
        create_access_token=AsyncMock(return_value=issued)
    )
    service._create_login_log = AsyncMock()
    service.authentication = SimpleNamespace(
        user_by_id=AsyncMock(
            return_value=SimpleNamespace(
                id=7,
                username="alice",
                status=StatusEnum.ENABLE.code,
                must_change_password=False,
            )
        )
    )

    # 1. 普通登录只使用第一方客户端及服务侧范围，不接收外部 client_id 参数。
    await service._create_token_after_login_success(
        7, "alice", LoginLogTypeEnum.LOGIN_USERNAME.code
    )
    service.oauth2_token_service.create_access_token.assert_awaited_once_with(
        7, UserTypeEnum.ADMIN.code, "default", ["user.read", "user.write"]
    )

    # 2. 扫码登录保留显式更窄范围（包括空范围），不回退成完整客户端范围。
    service.oauth2_token_service.create_access_token.reset_mock()
    qr_session = LoginSession(
        application_id="admin",
        domain="admin",
        token_digest="a" * 64,
        session_id="sess-qr",
        family_id="fam-qr",
        account_id="7",
        realm=SecurityRealm.ACCOUNT,
        expires_at=now + timedelta(minutes=10),
        revoked=False,
        account_enabled=True,
        credential_revision=1,
        current_credential_revision=1,
        authorization_revision="1:1",
        scopes=frozenset({"user.read"}),
    )
    await service.qr_login(qr_session)
    service.oauth2_token_service.create_access_token.assert_awaited_once_with(
        7, UserTypeEnum.ADMIN.code, "default", ["user.read"]
    )

    service.oauth2_token_service.create_access_token.reset_mock()
    empty_scope_session = LoginSession(
        application_id="admin",
        domain="admin",
        token_digest="c" * 64,
        session_id="sess-qr-empty",
        family_id="fam-qr-empty",
        account_id="7",
        realm=SecurityRealm.ACCOUNT,
        expires_at=now + timedelta(minutes=10),
        revoked=False,
        account_enabled=True,
        credential_revision=1,
        current_credential_revision=1,
        authorization_revision="1:1",
        scopes=frozenset(),
    )
    await service.qr_login(empty_scope_session)
    service.oauth2_token_service.create_access_token.assert_awaited_once_with(
        7, UserTypeEnum.ADMIN.code, "default", []
    )

    # 3. 扫码显式范围越界时直接拒绝，不得签发。
    service.oauth2_token_service.create_access_token.reset_mock()
    over_scope_session = LoginSession(
        application_id="admin",
        domain="admin",
        token_digest="b" * 64,
        session_id="sess-qr-2",
        family_id="fam-qr-2",
        account_id="7",
        realm=SecurityRealm.ACCOUNT,
        expires_at=now + timedelta(minutes=10),
        revoked=False,
        account_enabled=True,
        credential_revision=1,
        current_credential_revision=1,
        authorization_revision="1:1",
        scopes=frozenset({"admin.all"}),
    )
    with pytest.raises(ServiceException) as scope_err:
        await service.qr_login(over_scope_session)
    assert scope_err.value.error_code == ErrorCodeConstants.OAUTH2_CLIENT_SCOPE_OVER
    service.oauth2_token_service.create_access_token.assert_not_awaited()

    # 4. 第一方客户端配置空白时立即失败。
    service.settings = SimpleNamespace(default_client_id="   ")
    with pytest.raises(ServiceException) as client_err:
        await service._create_token_after_login_success(
            7, "alice", LoginLogTypeEnum.LOGIN_USERNAME.code
        )
    assert client_err.value.error_code == ErrorCodeConstants.OAUTH2_CLIENT_NOT_EXISTS


async def test_login_records_normalized_username_in_success_log():
    """账号密码登录成功后，登录日志记录规范化后的用户名，与注册入口口径一致。"""
    service = AuthAdminAuthServiceImpl()
    service._validate_captcha = AsyncMock()
    service.authenticate = AsyncMock(
        return_value=SimpleNamespace(id=7, username="alice", must_change_password=False)
    )
    service._create_token_after_login_success = AsyncMock(return_value="token-resp")

    result = await service.login(AuthLoginReqVO(username="Alice", password="Password123!"))
    assert result == "token-resp"
    service._create_token_after_login_success.assert_awaited_once_with(
        7, "alice", LoginLogTypeEnum.LOGIN_USERNAME.code
    )


async def test_send_bind_mobile_and_recovery_codes_bind_subject_and_revision():
    """重置密码与改绑手机号发码在投递时绑定主体与凭据版本，不投递时传空占位。"""
    user = SimpleNamespace(id=42, mobile="13800138000", credential_revision=5)
    service = AuthAdminAuthServiceImpl()
    service.captcha_service = SimpleNamespace(verification=AsyncMock(return_value=True))
    service.permission_service = SimpleNamespace(
        has_any_roles=AsyncMock(return_value=False),
        require_user_writable=AsyncMock(),
    )
    service.authentication = SimpleNamespace(
        user_by_mobile=AsyncMock(return_value=user),
        user_by_id=AsyncMock(return_value=user),
        mobile_taken=AsyncMock(return_value=False),
    )
    service.sms_code_service = SimpleNamespace(send_sms_code=AsyncMock(return_value=6))

    with _request_context():
        # 1. send_sms_code 重置密码（deliver=True）传主体与版本
        await service.send_sms_code(
            AuthSmsSendReqVO(
                mobile=user.mobile, scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code
            )
        )
        dto = service.sms_code_service.send_sms_code.await_args.args[0]
        assert dto.user_id == 42 and dto.credential_revision == 5
        assert service.sms_code_service.send_sms_code.await_args.kwargs["deliver"] is True

        # 2. send_recovery_code 短信重置（deliver=True）传主体与版本
        service.sms_code_service.send_sms_code.reset_mock()
        await service.send_recovery_code(AuthRecoverySendReqVO(channel="sms", mobile=user.mobile))
        dto = service.sms_code_service.send_sms_code.await_args.args[0]
        assert dto.user_id == 42 and dto.credential_revision == 5
        assert service.sms_code_service.send_sms_code.await_args.kwargs["deliver"] is True

        # 3. 未知或只读目标（deliver=False）必传 (None, None)
        service.sms_code_service.send_sms_code.reset_mock()
        service.permission_service.has_any_roles = AsyncMock(return_value=True)
        await service.send_recovery_code(AuthRecoverySendReqVO(channel="sms", mobile=user.mobile))
        dto = service.sms_code_service.send_sms_code.await_args.args[0]
        assert dto.user_id is None and dto.credential_revision is None
        assert service.sms_code_service.send_sms_code.await_args.kwargs["deliver"] is False

        # 4. 控制器向 send_bind_mobile_code 传入当前登录主体编号
        service.sms_code_service.send_sms_code.reset_mock()
        security = SimpleNamespace(require=Mock(return_value=SimpleNamespace(account_id="42")))
        await unwrap(AuthController.send_bind_mobile_code)(
            None, AuthBindMobileSmsSendReqVO(mobile="13800138999"), service, security
        )
        dto = service.sms_code_service.send_sms_code.await_args.args[0]
        assert dto.user_id == 42 and dto.credential_revision == 5
        assert service.sms_code_service.send_sms_code.await_args.kwargs["deliver"] is True

        # 5. 目标号码已被占用时，改绑发码不投递且传 (None, None)
        service.sms_code_service.send_sms_code.reset_mock()
        service.authentication.mobile_taken = AsyncMock(return_value=True)
        await service.send_bind_mobile_code(42, AuthBindMobileSmsSendReqVO(mobile="13800138999"))
        dto = service.sms_code_service.send_sms_code.await_args.args[0]
        assert dto.user_id is None and dto.credential_revision is None
        assert service.sms_code_service.send_sms_code.await_args.kwargs["deliver"] is False


async def test_sms_reset_and_bind_mobile_lock_row_and_verify_subject_revision():
    """短信重置密码与改绑手机号均在行锁事务内复核归属与凭据版本后再消费验证码。"""
    user = SimpleNamespace(id=42, mobile="13800138000", credential_revision=5)
    locked_row = SimpleNamespace(id=42, mobile="13800138000", credential_revision=5)

    @asynccontextmanager
    async def tx():
        yield SimpleNamespace(
            scalars=AsyncMock(return_value=SimpleNamespace(one_or_none=lambda: locked_row))
        )

    service = AuthAdminAuthServiceImpl()
    service.database = SimpleNamespace(transaction=tx)
    service.revisions = SimpleNamespace(advance=AsyncMock())
    service.permission_service = SimpleNamespace(require_user_writable=AsyncMock())
    service.authentication = SimpleNamespace(user_by_mobile=AsyncMock(return_value=None))
    service.sms_code_service = SimpleNamespace(use_sms_code=AsyncMock())
    service.user_service = SimpleNamespace(
        change_password=AsyncMock(),
        bind_verified_mobile=AsyncMock(),
    )

    with _request_context():
        # 1. 手机号未命中主体时直接报失效，不调用 use_sms_code
        with pytest.raises(ServiceException) as missing_err:
            await service.reset_password(
                AuthResetPasswordReqVO(
                    channel="sms", mobile="13800138000", code="123456", password="NewPassword1!"
                )
            )
        assert missing_err.value.error_code == ErrorCodeConstants.AUTH_RESET_CODE_INVALID
        service.sms_code_service.use_sms_code.assert_not_awaited()

        # 2. 锁内发现凭据版本已变更时拒绝消费与改密
        service.authentication.user_by_mobile = AsyncMock(return_value=user)
        locked_row.credential_revision = 6
        with pytest.raises(ServiceException) as rev_err:
            await service.reset_password(
                AuthResetPasswordReqVO(
                    channel="sms", mobile="13800138000", code="123456", password="NewPassword1!"
                )
            )
        assert rev_err.value.error_code == ErrorCodeConstants.AUTH_RESET_CODE_INVALID
        service.sms_code_service.use_sms_code.assert_not_awaited()

        # 3. 锁内一致时传 (user_id, credential_revision) 消费验证码并改密
        locked_row.credential_revision = 5
        await service.reset_password(
            AuthResetPasswordReqVO(
                channel="sms", mobile="13800138000", code="123456", password="NewPassword1!"
            )
        )
        use_dto = service.sms_code_service.use_sms_code.await_args.args[0]
        assert use_dto.user_id == 42 and use_dto.credential_revision == 5
        service.user_service.change_password.assert_awaited_once_with(42, "NewPassword1!")

        # 4. bind_mobile 锁行复核可写权限、带主体与版本消费验证码并走专用改绑写接口
        service.sms_code_service.use_sms_code.reset_mock()
        await service.bind_mobile(42, AuthBindMobileReqVO(mobile="13800138999", code="654321"))
        bind_dto = service.sms_code_service.use_sms_code.await_args.args[0]
        assert bind_dto.user_id == 42 and bind_dto.credential_revision == 5
        service.user_service.bind_verified_mobile.assert_awaited_once_with(42, "13800138999")


async def test_debug_code_is_rejected_for_admin_reset_and_bind_mobile_even_in_development():
    """开发环境开启调试手机号白名单时，重置密码与改绑手机仍严格拒绝调试码 8888。"""
    records = []
    now = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    user = SimpleNamespace(id=42, mobile="13800138000", credential_revision=3)

    @asynccontextmanager
    async def tx(*args, **kwargs):
        yield SimpleNamespace(
            scalars=AsyncMock(return_value=SimpleNamespace(one_or_none=lambda: user))
        )

    @asynccontextmanager
    async def lock(*args, **kwargs):
        yield

    async def insert(record):
        record.id = len(records) + 1
        record.create_time = now.replace(tzinfo=None)
        records.append(record)

    sms = SmsCodeServiceImpl()
    sms.environment = ApplicationEnvironmentEnum.DEVELOPMENT
    sms.settings = SimpleNamespace(
        begin_code=1000,
        end_code=9999,
        send_frequency=60,
        send_maximum_quantity_per_day=5,
        expire_times=600,
        max_attempts=5,
        debug_enabled=True,
        debug_mobiles={"13800138000"},
    )
    sms.system_settings = SimpleNamespace(message_signing_key=SecretStr("k" * 40))
    sms.dates = SimpleNamespace(now=lambda: now, to_timezone=lambda value: value)
    sms.database = SimpleNamespace(transaction=tx)
    sms.locks = SimpleNamespace(with_lock=lock)
    sms.cache = SimpleNamespace(eval_atomic=AsyncMock(return_value=1))
    sms.mapper = SimpleNamespace(
        select_last_by_mobile=AsyncMock(side_effect=lambda m, s: records[-1] if records else None),
        insert=AsyncMock(side_effect=insert),
        update_by_condition=AsyncMock(return_value=1),
    )
    sms.sender = SimpleNamespace(send_single_sms=AsyncMock())
    sms.use_sms_code = unwrap(SmsCodeServiceImpl.use_sms_code).__get__(sms)

    auth = AuthAdminAuthServiceImpl()
    auth.database = SimpleNamespace(transaction=tx)
    auth.revisions = SimpleNamespace(advance=AsyncMock())
    auth.captcha_service = SimpleNamespace(verification=AsyncMock(return_value=True))
    auth.permission_service = SimpleNamespace(
        has_any_roles=AsyncMock(return_value=False),
        require_user_writable=AsyncMock(),
    )
    auth.authentication = SimpleNamespace(
        user_by_mobile=AsyncMock(return_value=user),
        user_by_id=AsyncMock(return_value=user),
        mobile_taken=AsyncMock(return_value=False),
    )
    auth.sms_code_service = sms
    auth.user_service = SimpleNamespace(
        change_password=AsyncMock(),
        bind_verified_mobile=AsyncMock(),
    )

    with _request_context():
        await auth.send_recovery_code(AuthRecoverySendReqVO(channel="sms", mobile=user.mobile))
        assert records[-1].is_debug is False
        with pytest.raises(ServiceException) as reset_err:
            await auth.reset_password(
                AuthResetPasswordReqVO(
                    channel="sms", mobile=user.mobile, code="8888", password="NewPassword1!"
                )
            )
        assert reset_err.value.error_code == ErrorCodeConstants.AUTH_RESET_CODE_INVALID
        auth.user_service.change_password.assert_not_awaited()

        records.clear()
        await auth.send_bind_mobile_code(42, AuthBindMobileSmsSendReqVO(mobile=user.mobile))
        assert records[-1].is_debug is False
        with pytest.raises(ServiceException) as bind_err:
            await auth.bind_mobile(42, AuthBindMobileReqVO(mobile=user.mobile, code="8888"))
        assert bind_err.value.error_code == ErrorCodeConstants.SMS_CODE_NOT_CORRECT
        auth.user_service.bind_verified_mobile.assert_not_awaited()


@pytest.mark.parametrize(
    "error",
    [
        ServiceException(ErrorCodeConstants.MAIL_TEMPLATE_DISABLED),
        IllegalArgumentException(msg="邮件参数缺失"),
        SecurityException(SecurityErrorCodes.DENIED),
        MQException(MQErrorCodes.CAPACITY),
        _after_commit_with_cause(ServiceException(ErrorCodeConstants.MAIL_TEMPLATE_DISABLED)),
    ],
)
async def test_email_reset_definite_rejection_invalidates_challenge_and_keeps_rate_limit(
    monkeypatch, error
):
    """找回密码邮件确认未被受理时立即作废已存挑战、保留限流计数，且对外保持同形响应。"""
    now = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    user = SimpleNamespace(id=7, email="alice@example.com", credential_revision=3)
    cache_store: dict[str, dict] = {}

    @asynccontextmanager
    async def lock(*args, **kwargs):
        yield

    @asynccontextmanager
    async def tx():
        yield SimpleNamespace(
            scalars=AsyncMock(return_value=SimpleNamespace(one_or_none=lambda: user))
        )

    async def cache_get(key, identifier):
        return SimpleNamespace(hit=identifier in cache_store, value=cache_store.get(identifier))

    async def cache_set(key, identifier, value, **kwargs):
        cache_store[identifier] = value

    monkeypatch.setattr(
        "module_system.service.auth.auth_admin_auth_service_impl.secrets.randbelow",
        lambda limit: 123456,
    )
    auth = AuthAdminAuthServiceImpl()
    auth.authentication = SimpleNamespace(user_by_email=AsyncMock(return_value=user))
    auth.permission_service = SimpleNamespace(
        has_any_roles=AsyncMock(return_value=False),
        require_user_writable=AsyncMock(),
    )
    auth.locks = SimpleNamespace(with_lock=lock)
    auth.database = SimpleNamespace(transaction=tx)
    auth.cache = SimpleNamespace(
        get=AsyncMock(side_effect=cache_get), set=AsyncMock(side_effect=cache_set)
    )
    auth.date_utils = SimpleNamespace(now=lambda: now, to_timezone=lambda value: value)
    auth.settings = SimpleNamespace(message_signing_key=SecretStr("m" * 40))
    auth.reset_settings = SimpleNamespace(
        resend_seconds=60,
        max_daily=5,
        expire_seconds=600,
        max_attempts=5,
        mail_template_code="reset",
    )
    auth.mail_sender = SimpleNamespace(send_single_mail=AsyncMock(side_effect=error))
    auth.user_service = SimpleNamespace(change_password=AsyncMock())

    messages: list[str] = []
    sink = logger.add(messages.append, level="ERROR")
    try:
        length = await auth._send_email_reset_code(user.email)
    finally:
        logger.remove(sink)

    assert length == 6
    assert any("delivery_status=rejected" in msg for msg in messages)
    identifier = auth._email_identifier(user.email)
    state = EmailResetStateBO.model_validate(cache_store[identifier])
    assert state.invalidated is True
    assert state.user_id is None and state.credential_revision is None
    assert state.daily_count == 1

    with pytest.raises(ServiceException) as reset_err:
        await auth._reset_email_password(user.email, "123456", "NewPassword1!")
    assert reset_err.value.error_code == ErrorCodeConstants.AUTH_RESET_CODE_INVALID
    auth.user_service.change_password.assert_not_awaited()


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("smtp timeout"),
        MessageResultUnknown("unknown"),
        DatabaseException(),
        ServerException(GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR),
        RemoteServiceException(),
        ThirdPartyException(),
        _after_commit_with_cause(ServerException(GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR)),
    ],
)
async def test_email_reset_unknown_failure_preserves_challenge_and_logs_unknown(monkeypatch, error):
    """找回密码邮件投递结果未知时保留挑战以防误作废已发出邮件，并记录 unknown 状态。"""
    now = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    user = SimpleNamespace(id=7, email="alice@example.com", credential_revision=3)
    cache_store: dict[str, dict] = {}

    @asynccontextmanager
    async def lock(*args, **kwargs):
        yield

    @asynccontextmanager
    async def tx():
        yield SimpleNamespace(
            scalars=AsyncMock(return_value=SimpleNamespace(one_or_none=lambda: user))
        )

    async def cache_get(key, identifier):
        return SimpleNamespace(hit=identifier in cache_store, value=cache_store.get(identifier))

    async def cache_set(key, identifier, value, **kwargs):
        cache_store[identifier] = value

    monkeypatch.setattr(
        "module_system.service.auth.auth_admin_auth_service_impl.secrets.randbelow",
        lambda limit: 123456,
    )
    auth = AuthAdminAuthServiceImpl()
    auth.authentication = SimpleNamespace(user_by_email=AsyncMock(return_value=user))
    auth.permission_service = SimpleNamespace(
        has_any_roles=AsyncMock(return_value=False),
        require_user_writable=AsyncMock(),
    )
    auth.locks = SimpleNamespace(with_lock=lock)
    auth.database = SimpleNamespace(transaction=tx)
    auth.cache = SimpleNamespace(
        get=AsyncMock(side_effect=cache_get), set=AsyncMock(side_effect=cache_set)
    )
    auth.date_utils = SimpleNamespace(now=lambda: now, to_timezone=lambda value: value)
    auth.settings = SimpleNamespace(message_signing_key=SecretStr("m" * 40))
    auth.reset_settings = SimpleNamespace(
        resend_seconds=60,
        max_daily=5,
        expire_seconds=600,
        max_attempts=5,
        mail_template_code="reset",
    )
    auth.mail_sender = SimpleNamespace(send_single_mail=AsyncMock(side_effect=error))
    auth.user_service = SimpleNamespace(change_password=AsyncMock())

    messages: list[str] = []
    sink = logger.add(messages.append, level="ERROR")
    try:
        length = await auth._send_email_reset_code(user.email)
    finally:
        logger.remove(sink)

    assert length == 6
    assert any("delivery_status=unknown" in msg for msg in messages)
    identifier = auth._email_identifier(user.email)
    state = EmailResetStateBO.model_validate(cache_store[identifier])
    assert state.invalidated is False
    assert state.user_id == 7 and state.credential_revision == 3

    await auth._reset_email_password(user.email, "123456", "NewPassword1!")
    auth.user_service.change_password.assert_awaited_once_with(7, "NewPassword1!")


async def test_authenticate_and_security_api_share_normalized_username_and_isolate_domains():
    """登录查询与登录锁共用同一规范化账号口径，且管理端与会员端双域同名互不锁定。"""
    auth = AuthAdminAuthServiceImpl()
    auth.security_settings = SimpleNamespace(default_domain="admin")
    auth.login_lock_settings = LoginLockSettings(
        enabled=True,
        max_failures=5,
        lock_seconds=900,
        failure_window_seconds=900,
        scope="username",
    )
    auth.login_locks = SimpleNamespace(
        remaining_seconds=AsyncMock(return_value=0),
        record_failure=AsyncMock(return_value=0),
        record_success=AsyncMock(return_value=0),
    )
    user = SimpleNamespace(id=7, username="alice", password="hash", status=StatusEnum.ENABLE.code)
    auth.authentication = SimpleNamespace(user_by_username=AsyncMock(return_value=user))
    auth.passwords = SimpleNamespace(
        is_valid_hash=Mock(return_value=True), verify=AsyncMock(return_value=True)
    )
    auth._dummy_password_hash = "dummy"

    await auth.authenticate("Alice", "Password1!")
    auth.authentication.user_by_username.assert_awaited_once_with("alice")
    auth.login_locks.remaining_seconds.assert_awaited_once_with("admin:alice")
    auth.login_locks.record_success.assert_awaited_once_with("admin:alice")

    security_api = AuthSecurityApiImpl()
    security_api.login_lock_settings = auth.login_lock_settings
    security_api.login_locks = SimpleNamespace(
        remaining_seconds=AsyncMock(return_value=0),
        record_failure=AsyncMock(return_value=0),
        record_success=AsyncMock(return_value=0),
    )
    await security_api.record_login_failure("admin", "SameUser", "192.0.2.1")
    await security_api.record_login_failure("member", "SameUser", "192.0.2.1")
    assert [call.args[0] for call in security_api.login_locks.record_failure.await_args_list] == [
        "admin:sameuser",
        "member:sameuser",
    ]

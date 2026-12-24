import hashlib
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, Request
from loguru import logger
from pydantic import ValidationError
from starlette.requests import HTTPConnection

from fixtures.config_factory import ConfigFactory
from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from framework.starter_cache.core.cache_key_resolver import CacheKeyResolver
from framework.starter_cache.public import CacheErrorCodes, CacheException
from framework.starter_config.provider.bootstrap_config_error import BootstrapConfigError
from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_config.public import ConfigProvider
from framework.starter_protection.config.protection_settings import ProtectionSettings
from framework.starter_protection.definitions.constants.protection_error_codes import (
    ProtectionErrorCodes,
)
from framework.starter_protection.exception.protection_exception import ProtectionException
from framework.starter_protection.ratelimiter.rate_limit_result import RateLimitResult
from framework.starter_protection.ratelimiter.rate_limit_rule import RateLimitRule
from framework.starter_security.public import PasswordEncoder
from framework.starter_web.public import RequestContext
from module_system.config.login_lock_settings import LoginLockSettings
from module_system.controller.admin.auth.auth_controller import AuthController
from module_system.dal.cache.login_lock_redis_dao import LoginLockRedisDAO
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.logger.logger_login_result_enum import LoggerLoginResultEnum
from module_system.service.auth.auth_admin_auth_service_impl import AuthAdminAuthServiceImpl

pytestmark = pytest.mark.unit
VALID_HASH = "$2b$12$" + "A" * 21 + "." + "A" * 31
DUMMY_HASH = "$2b$12$" + "B" * 21 + "." + "B" * 31


def lock_settings(**overrides):
    return LoginLockSettings(
        **(ConfigFactory.values()["config"]["models"]["login_lock"] | overrides)
    )


@pytest.fixture
async def auth_service():
    service = AuthAdminAuthServiceImpl()
    service.security_settings = SimpleNamespace(default_domain="admin")
    service.login_lock_settings = lock_settings()
    service.login_locks = SimpleNamespace(
        remaining_seconds=AsyncMock(return_value=0),
        record_failure=AsyncMock(return_value=0),
        record_success=AsyncMock(return_value=0),
    )
    service.authentication = SimpleNamespace(
        user_by_username=AsyncMock(
            return_value=SimpleNamespace(
                id=123,
                username="TestUser",
                password=VALID_HASH,
                status=StatusEnum.ENABLE.code,
            )
        )
    )
    service.passwords = SimpleNamespace(
        hash=AsyncMock(return_value=DUMMY_HASH),
        is_valid_hash=PasswordEncoder.is_valid_hash,
        verify=AsyncMock(return_value=False),
    )
    service._create_login_log = AsyncMock()
    await service.initialize_dummy_password()
    return service


async def test_fifth_failure_locks_and_locked_attempt_skips_lookup_and_bcrypt(auth_service):
    service = auth_service
    service.login_locks.record_failure.side_effect = [0, 0, 0, 0, 900]
    for index in range(5):
        with pytest.raises(ServiceException) as error:
            await service.authenticate("TestUser", "incorrect")
        assert error.value.error_code is (
            ErrorCodeConstants.AUTH_LOGIN_LOCKED
            if index == 4
            else ErrorCodeConstants.AUTH_LOGIN_BAD_CREDENTIALS
        )
    service.passwords.verify.reset_mock()
    service.authentication.user_by_username.reset_mock()
    service.login_locks.remaining_seconds.return_value = 61
    with pytest.raises(ServiceException) as error:
        await service.authenticate("TESTUSER", "correct")
    assert error.value.error_code is ErrorCodeConstants.AUTH_LOGIN_LOCKED
    assert "2 分钟" in error.value.msg
    assert service._create_login_log.await_args.args[-1] == LoggerLoginResultEnum.USER_LOCKED.code
    service.passwords.verify.assert_not_awaited()
    service.authentication.user_by_username.assert_not_awaited()


async def test_success_clears_failures_and_uses_original_password_hash(auth_service):
    auth_service.passwords.verify.return_value = True
    user = await auth_service.authenticate("TestUser", "correct")
    assert user.id == 123
    auth_service.passwords.verify.assert_awaited_once_with("correct", VALID_HASH)
    auth_service.login_locks.record_success.assert_awaited_once_with("admin:testuser")
    auth_service.login_locks.record_failure.assert_not_awaited()


@pytest.mark.parametrize("scope", ["username", "username_ip"])
async def test_lock_scope_counts_failures_across_client_ips(auth_service, scope):
    service = auth_service
    service.login_lock_settings = lock_settings(scope=scope, max_failures=2)
    failures = defaultdict(int)

    def remaining(identifier):
        return 900 if failures[identifier] >= 2 else 0

    def record_failure(identifier):
        failures[identifier] += 1
        return remaining(identifier)

    service.login_locks.remaining_seconds.side_effect = remaining
    service.login_locks.record_failure.side_effect = record_failure

    async def authenticate_from(ip, username, password):
        with RequestContext.bind(HTTPConnection({"type": "http", "headers": []}), "scope-test", ip):
            return await service.authenticate(username, password)

    for index, ip in enumerate(("192.0.2.1", "192.0.2.2")):
        with pytest.raises(ServiceException) as error:
            await authenticate_from(ip, "TestUser" if index == 0 else "TESTUSER", "incorrect")
        assert error.value.error_code is (
            ErrorCodeConstants.AUTH_LOGIN_LOCKED
            if scope == "username" and index == 1
            else ErrorCodeConstants.AUTH_LOGIN_BAD_CREDENTIALS
        )
    assert [call.args[0] for call in service.login_locks.record_failure.await_args_list] == (
        ["admin:testuser", "admin:testuser"]
        if scope == "username"
        else ["admin:testuser\n192.0.2.1", "admin:testuser\n192.0.2.2"]
    )

    with pytest.raises(ServiceException) as error:
        await authenticate_from("192.0.2.1", "TestUser", "incorrect")
    assert error.value.error_code is ErrorCodeConstants.AUTH_LOGIN_LOCKED

    service.passwords.verify.return_value = True
    if scope == "username":
        with pytest.raises(ServiceException) as error:
            await authenticate_from("192.0.2.2", "TESTUSER", "correct")
        assert error.value.error_code is ErrorCodeConstants.AUTH_LOGIN_LOCKED
        service.login_locks.record_success.assert_not_awaited()
    else:
        user = await authenticate_from("192.0.2.2", "TESTUSER", "correct")
        assert user.id == 123
        service.login_locks.record_success.assert_awaited_once_with("admin:testuser\n192.0.2.2")

    with pytest.raises(ServiceException) as error:
        await authenticate_from("192.0.2.1", "testuser", "correct")
    assert error.value.error_code is ErrorCodeConstants.AUTH_LOGIN_LOCKED


@pytest.mark.parametrize("scope", ["username", "username_ip"])
@pytest.mark.parametrize("operation", ["remaining_seconds", "record_failure", "record_success"])
async def test_locked_login_logs_original_username(auth_service, scope, operation):
    auth_service.login_lock_settings = lock_settings(scope=scope)
    getattr(auth_service.login_locks, operation).return_value = 900
    auth_service.passwords.verify.return_value = operation == "record_success"
    del auth_service._create_login_log
    auth_service.login_log_service = SimpleNamespace(create_login_log=AsyncMock())
    with (
        RequestContext.bind(
            HTTPConnection({"type": "http", "headers": []}), "log-test", "192.0.2.1"
        ),
        pytest.raises(ServiceException) as error,
    ):
        await auth_service.authenticate("MixedAccount", "input")
    assert error.value.error_code is ErrorCodeConstants.AUTH_LOGIN_LOCKED
    log = auth_service.login_log_service.create_login_log.await_args.args[0]
    assert log.username == "MixedAccount"
    assert log.user_ip == "192.0.2.1"
    assert log.result == LoggerLoginResultEnum.USER_LOCKED.code
    identifier = "admin:mixedaccount" if scope == "username" else "admin:mixedaccount\n192.0.2.1"
    getattr(auth_service.login_locks, operation).assert_awaited_once_with(identifier)


async def test_missing_account_counts_and_verifies_fixed_dummy_hash(auth_service):
    auth_service.authentication.user_by_username.return_value = None
    for _ in range(2):
        with pytest.raises(ServiceException) as error:
            await auth_service.authenticate("missing", "incorrect")
        assert error.value.error_code is ErrorCodeConstants.AUTH_LOGIN_BAD_CREDENTIALS
    auth_service.passwords.hash.assert_awaited_once()
    assert [call.args for call in auth_service.passwords.verify.await_args_list] == [
        ("incorrect", DUMMY_HASH)
    ] * 2
    assert auth_service.login_locks.record_failure.await_count == 2


@pytest.mark.parametrize("hashed", ["", None, "invalid-secret-hash", "$2b$12$" + "x" * 53])
async def test_invalid_stored_hash_is_logged_without_content_and_counts(auth_service, hashed):
    auth_service.authentication.user_by_username.return_value.password = hashed
    messages = []
    sink = logger.add(messages.append, level="WARNING")
    try:
        with pytest.raises(ServiceException) as error:
            await auth_service.authenticate("TestUser", "incorrect")
    finally:
        logger.remove(sink)
    assert error.value.error_code is ErrorCodeConstants.AUTH_LOGIN_BAD_CREDENTIALS
    auth_service.passwords.verify.assert_awaited_once_with("incorrect", DUMMY_HASH)
    auth_service.login_locks.record_failure.assert_awaited_once()
    assert any("非法密码哈希" in message for message in messages)
    if hashed:
        assert all(hashed not in message for message in messages)


@pytest.mark.parametrize("password", ["a" * 73, "汉" * 25, ""])
async def test_out_of_boundary_password_from_direct_caller_counts_without_bcrypt(
    auth_service, password
):
    with pytest.raises(ServiceException) as error:
        await auth_service.authenticate("TestUser", password)
    assert error.value.error_code is ErrorCodeConstants.AUTH_LOGIN_BAD_CREDENTIALS
    auth_service.passwords.verify.assert_not_awaited()
    auth_service.login_locks.record_failure.assert_awaited_once()


async def test_correct_password_for_disabled_account_does_not_count(auth_service):
    auth_service.authentication.user_by_username.return_value.status = StatusEnum.DISABLE.code
    auth_service.passwords.verify.return_value = True
    with pytest.raises(ServiceException) as error:
        await auth_service.authenticate("TestUser", "correct")
    assert error.value.error_code is ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED
    auth_service.login_locks.record_failure.assert_not_awaited()
    auth_service.login_locks.record_success.assert_not_awaited()


@pytest.mark.parametrize("scope", ["username", "username_ip"])
async def test_disabled_lock_does_not_access_cache_or_require_request_context(auth_service, scope):
    auth_service.login_lock_settings = lock_settings(enabled=False, scope=scope)
    with pytest.raises(ServiceException):
        await auth_service.authenticate("TestUser", "incorrect")
    auth_service.passwords.verify.return_value = True
    await auth_service.authenticate("TestUser", "correct")
    for operation in vars(auth_service.login_locks).values():
        operation.assert_not_awaited()


@pytest.mark.parametrize("operation", ["remaining_seconds", "record_failure", "record_success"])
async def test_cache_unavailable_fails_closed(auth_service, operation):
    failure = CacheException(CacheErrorCodes.OPERATION_FAILED)
    getattr(auth_service.login_locks, operation).side_effect = failure
    auth_service.passwords.verify.return_value = operation == "record_success"
    with pytest.raises(CacheException) as error:
        await auth_service.authenticate("TestUser", "input")
    assert error.value is failure


async def test_concurrent_lock_is_not_cleared_by_success(auth_service):
    auth_service.passwords.verify.return_value = True
    auth_service.login_locks.record_success.return_value = 30
    with pytest.raises(ServiceException) as error:
        await auth_service.authenticate("TestUser", "correct")
    assert error.value.error_code is ErrorCodeConstants.AUTH_LOGIN_LOCKED


@pytest.mark.parametrize("operation", ["remaining_seconds", "record_failure", "record_success"])
@pytest.mark.parametrize(
    "identifier",
    ["admin:mixedaccount", "admin:mixedaccount\n192.0.2.1", "admin:mixedaccount\n2001:DB8::1"],
)
async def test_cache_hashes_exact_lock_identifier_without_exposing_it(operation, identifier):
    dao = LoginLockRedisDAO()
    dao.settings = lock_settings()
    dao._cache_handler = SimpleNamespace(eval_atomic=AsyncMock(return_value=0))
    await getattr(dao, operation)(identifier)
    assert dao._cache_handler.eval_atomic.await_args.args[1] == (
        hashlib.sha256(identifier.encode("utf-8")).hexdigest(),
    )


@pytest.mark.parametrize("scope", ["username", "username_ip"])
async def test_login_lock_uses_configured_domain_for_same_username(auth_service, scope):
    auth_service.login_lock_settings = lock_settings(scope=scope)
    keys = set()
    for domain in ("admin", "member"):
        auth_service.security_settings.default_domain = domain
        with RequestContext.bind(
            HTTPConnection({"type": "http", "headers": []}), "login", "192.0.2.1"
        ):
            with pytest.raises(ServiceException) as error:
                await auth_service.authenticate("SameUser", "incorrect")
        assert error.value.error_code is ErrorCodeConstants.AUTH_LOGIN_BAD_CREDENTIALS
        identifier = f"{domain}:sameuser"
        if scope == "username_ip":
            identifier += "\n192.0.2.1"
        assert auth_service.login_locks.remaining_seconds.await_args.args == (identifier,)
        assert auth_service.login_locks.record_failure.await_args.args == (identifier,)
        digest = hashlib.sha256(identifier.encode()).hexdigest()
        key = CacheKeyResolver.build_full_key(SystemCacheKeyConstants.LOGIN_LOCK, digest)
        assert key == f"system:login_lock:{digest}"
        keys.add(key)
    assert len(keys) == 2


@pytest.mark.parametrize(
    "overrides,environ,expected",
    [
        ({}, {}, "username"),
        ({"scope": "username_ip"}, {}, "username_ip"),
        ({}, {"LOGIN_LOCK_SCOPE": "username_ip"}, "username_ip"),
        ({"scope": "username_ip"}, {"LOGIN_LOCK_SCOPE": "username"}, "username"),
    ],
)
def test_login_lock_scope_uses_yaml_default_and_environment_override(
    config_dir, overrides, environ, expected
):
    root = config_dir({"config": {"models": {"login_lock": overrides}}})
    bootstrap = BootstrapConfigProvider.load(root, app_env="dev", environ=environ)
    configuration = ConfigProvider(bootstrap, (LoginLockSettings,))
    try:
        assert configuration.get_config(LoginLockSettings).scope == expected
    finally:
        configuration.close()


@pytest.mark.parametrize("scope", ["ip", "USERNAME", ""])
@pytest.mark.parametrize("source", ["yaml", "environment"])
def test_invalid_login_lock_scope_fails_startup_configuration(config_dir, scope, source):
    overrides = {"scope": scope} if source == "yaml" else {}
    environ = {"LOGIN_LOCK_SCOPE": scope} if source == "environment" else {}
    root = config_dir({"config": {"models": {"login_lock": overrides}}})
    bootstrap = BootstrapConfigProvider.load(root, app_env="dev", environ=environ)
    with pytest.raises(BootstrapConfigError, match=r"config\.models\.login_lock\.scope"):
        ConfigProvider(bootstrap, (LoginLockSettings,))


@pytest.mark.parametrize("field", ["max_failures", "failure_window_seconds", "lock_seconds"])
@pytest.mark.parametrize("value", [0, -1, 1.5, 1.0, True])
def test_invalid_lock_configuration(field, value):
    with pytest.raises(ValidationError):
        LoginLockSettings(
            **(ConfigFactory.values()["config"]["models"]["login_lock"] | {field: value})
        )


def test_password_encoder_max_bytes_and_hash_validation():
    assert PasswordEncoder.MAX_BYTES == 72
    assert PasswordEncoder.is_valid_hash(VALID_HASH) is True
    assert PasswordEncoder.is_valid_hash("$2b$12$" + "x" * 53) is False
    assert PasswordEncoder.is_valid_hash("invalid") is False


async def test_login_endpoint_rate_limit_capacity_allows_account_lock():
    settings = ProtectionSettings.model_validate(
        ConfigFactory.values()["config"]["models"]["protection"]
    )
    acquire = AsyncMock(return_value=RateLimitResult("rejected", retry_after_ms=1000))
    app = FastAPI()
    app.state.protection = SimpleNamespace(
        settings=settings, rate_limiter=SimpleNamespace(acquire=acquire)
    )
    request = Request({"type": "http", "app": app, "headers": []})
    with (
        RequestContext.bind(request, "login-rate-test", "198.51.100.42"),
        pytest.raises(ProtectionException) as caught,
    ):
        await AuthController.login(request=request, response=None, req_vo=None)
    assert caught.value.error_code is ProtectionErrorCodes.RATE_LIMITED
    assert acquire.call_args.args[0] == "system.auth.login"
    assert acquire.call_args.kwargs["rule"] == RateLimitRule(
        algorithm="fixed", capacity=20, window_ms=60000
    )


def test_user_locked_enum_and_dict_seed_exist():
    assert LoggerLoginResultEnum.USER_LOCKED.code == 21
    assert LoggerLoginResultEnum.USER_LOCKED.label == "账号已锁定"
    root = Path(__file__).resolve().parents[2]
    mysql_seed = (root / "dushan-backend/sql/mysql/system/02_system_dict_data.sql").read_text(
        encoding="utf-8"
    )
    assert "(10200000020999, 7, '账号已锁定', '21', 'system_login_result'" in mysql_seed

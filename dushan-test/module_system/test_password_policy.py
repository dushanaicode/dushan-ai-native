import inspect
from importlib.resources import files
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr, ValidationError

from fixtures.config_factory import ConfigFactory
from framework.common.exception import ServiceException
from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_config.provider.config_provider import ConfigProvider
from framework.starter_di.config.di_settings import DiSettings
from framework.starter_di.core.di_container import DiContainer
from framework.starter_di.public import DiException
from module_system.config.login_lock_settings import LoginLockSettings
from module_system.config.password_policy_settings import PasswordPolicySettings
from module_system.config.system_settings import SystemSettings
from module_system.controller.admin.auth.vo.auth.auth_register_req_vo import AuthRegisterReqVO
from module_system.controller.admin.user.vo.user.user_create_req_vo import UserCreateReqVO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.auth.password_policy_service_impl import PasswordPolicyServiceImpl
from module_system.service.user.admin_user_service_impl import AdminUserServiceImpl

pytestmark = pytest.mark.unit


def policy(*, default_password="dushan123", **settings):
    return PasswordPolicyServiceImpl(
        PasswordPolicySettings(
            **(ConfigFactory.values()["config"]["models"]["password_policy"] | settings)
        ),
        SimpleNamespace(
            default_password=None if default_password is None else SecretStr(default_password)
        ),
    )


@pytest.mark.parametrize("password", ["Abc!2345", "安全密码测试八字", "dushan123"])
def test_eight_character_passwords_and_import_default_pass(password):
    policy().validate_new_password(password, "testuser")


def test_seven_characters_and_utf8_byte_limit_are_rejected():
    for password, code in [
        ("Abc!234", ErrorCodeConstants.USER_PASSWORD_TOO_SHORT),
        ("汉" * 25, ErrorCodeConstants.USER_PASSWORD_TOO_LONG),
    ]:
        with pytest.raises(ServiceException) as error:
            policy().validate_new_password(password, None)
        assert error.value.error_code is code
    policy().validate_new_password("汉" * 24, None)


@pytest.mark.parametrize("password,username", [("  PaSsWoRd  ", None), (" account1 ", "ACCOUNT1")])
def test_weak_password_switch_and_normalization(password, username):
    with pytest.raises(ServiceException) as error:
        policy().validate_new_password(password, username)
    assert error.value.error_code is ErrorCodeConstants.USER_PASSWORD_TOO_WEAK
    policy(weak_password_check_enabled=False).validate_new_password(password, username)


def test_custom_weak_password_file_is_loaded_once_and_replaces_builtin(tmp_path):
    path = tmp_path / "weak-passwords.txt"
    path.write_text("# 人工测试表\n\n  CuStOm123  \n", encoding="utf-8")
    service = policy(weak_password_file=path)
    path.write_text("Different123\n", encoding="utf-8")
    with pytest.raises(ServiceException):
        service.validate_new_password("CUSTOM123", None)
    service.validate_new_password("password", None)
    service.validate_new_password("Different123", None)


def test_builtin_word_list_contract():
    words = [
        line.strip()
        for line in files("module_system")
        .joinpath("resources/weak_passwords.txt")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert 200 <= len(words) <= 1000
    assert all(len(word) >= 8 for word in words)
    assert len(words) == len(set(words))
    assert "dushan123" not in words
    assert {"12345678", "password", "1qaz2wsx", "woaini1314", "admin888"} <= set(words)


@pytest.mark.parametrize("value", [7, 73, 0, 8.5, 8.0, True])
def test_invalid_minimum_length(value):
    with pytest.raises(ValidationError):
        PasswordPolicySettings(
            **(
                ConfigFactory.values()["config"]["models"]["password_policy"]
                | {"min_length": value}
            )
        )


def test_custom_word_file_must_be_absolute_existing_and_readable(tmp_path):
    for path in ("relative.txt", tmp_path / "missing.txt", tmp_path):
        with pytest.raises(ValidationError, match="weak_password_file"):
            PasswordPolicySettings(
                **(
                    ConfigFactory.values()["config"]["models"]["password_policy"]
                    | {"weak_password_file": path}
                )
            )


@pytest.mark.parametrize(
    "password,settings,reason",
    [
        ("Abc!234", {}, "不能少于"),
        ("password", {}, "过于简单"),
        ("汉" * 25, {}, "UTF-8"),
        ("dushan123", {"min_length": 10}, "不能少于"),
    ],
)
async def test_invalid_import_password_fails_container_startup(
    config_dir, password, settings, reason
):
    root = config_dir(
        {
            "config": {
                "models": {
                    "system": {"default_password": password},
                    "password_policy": settings,
                }
            }
        }
    )
    provider = ConfigProvider(
        BootstrapConfigProvider.load(root, environ={}),
        (SystemSettings, PasswordPolicySettings),
    )
    container = DiContainer(
        (PasswordPolicyServiceImpl,),
        configuration=provider,
        settings=ConfigFactory.build(DiSettings, "di"),
        enabled_modules=frozenset(),
    )
    try:
        with pytest.raises(DiException) as error:
            await container.startup()
        cause = error.value
        while cause.__cause__ is not None:
            cause = cause.__cause__
        assert isinstance(cause, ValueError)
        assert "config.models.system.default_password" in str(cause)
        assert reason in str(cause)
        assert password not in str(cause).split("：", 1)[1]
    finally:
        await container.shutdown()
        provider.close()


def test_null_import_password_and_disabled_weak_check():
    policy(default_password=None)
    policy(default_password="password", weak_password_check_enabled=False)


def test_environment_settings_use_declared_prefixes(config_dir):
    provider = ConfigProvider(
        BootstrapConfigProvider.load(
            config_dir(),
            environ={
                "PASSWORD_POLICY_MIN_LENGTH": "10",
                "PASSWORD_POLICY_WEAK_PASSWORD_CHECK_ENABLED": "false",
                "LOGIN_LOCK_MAX_FAILURES": "3",
                "LOGIN_LOCK_ENABLED": "false",
            },
        ),
        (PasswordPolicySettings, LoginLockSettings),
    )
    try:
        password = provider.get_config(PasswordPolicySettings)
        lock = provider.get_config(LoginLockSettings)
        assert password.min_length == 10 and not password.weak_password_check_enabled
        assert lock.max_failures == 3 and not lock.enabled
    finally:
        provider.close()


@pytest.mark.parametrize("entry", ["create_user", "register_user", "change_password"])
@pytest.mark.parametrize("password", ["short12", "password", "TestUser"])
async def test_all_password_setting_paths_reject_before_persistence(entry, password):
    service = AdminUserServiceImpl()
    service.password_policy = policy()
    service.settings = SimpleNamespace(user_register_enabled=True)
    service.revisions = SimpleNamespace(advance=AsyncMock())
    service.user_mapper = SimpleNamespace(insert=AsyncMock(), update_by_condition=AsyncMock())
    service.password_encoder = SimpleNamespace(hash=AsyncMock())
    service._validate_user_exists = AsyncMock(return_value=SimpleNamespace(username="TestUser"))
    function = inspect.unwrap(getattr(AdminUserServiceImpl, entry))
    with pytest.raises(ServiceException):
        if entry == "change_password":
            await function(service, 1, password)
        else:
            model = UserCreateReqVO if entry == "create_user" else AuthRegisterReqVO
            await function(service, model(username="TestUser", nickname="测试", password=password))
    service.user_mapper.insert.assert_not_awaited()
    service.user_mapper.update_by_condition.assert_not_awaited()
    service.password_encoder.hash.assert_not_awaited()

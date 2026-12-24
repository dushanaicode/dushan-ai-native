from importlib.resources import files

from framework.common.exception import ServiceException
from framework.starter_di.public import service
from framework.starter_security.public import PasswordEncoder
from module_system.config.password_policy_settings import PasswordPolicySettings
from module_system.config.system_settings import SystemSettings
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.auth.password_policy_service import PasswordPolicyService


@service(interface=PasswordPolicyService)
class PasswordPolicyServiceImpl(PasswordPolicyService):
    """创建时加载弱口令表并校验导入初始密码；设置密码的入口统一调用。"""

    def __init__(self, settings: PasswordPolicySettings, system_settings: SystemSettings):
        self.settings = settings
        source = (
            files("module_system").joinpath("resources/weak_passwords.txt")
            if settings.weak_password_file is None
            else settings.weak_password_file
        )
        self._weak_passwords = {
            line.strip().lower()
            for line in source.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        }
        if system_settings.default_password is not None:
            try:
                self.validate_new_password(
                    system_settings.default_password.get_secret_value(), None
                )
            except ServiceException as error:
                raise ValueError(
                    "config.models.system.default_password 不满足 password_policy：" + error.msg
                ) from None

    def validate_new_password(self, password: str, username: str | None) -> None:
        if len(password) < self.settings.min_length:
            raise ServiceException(
                ErrorCodeConstants.USER_PASSWORD_TOO_SHORT, self.settings.min_length
            )
        if len(password.encode("utf-8")) > PasswordEncoder.MAX_BYTES:
            raise ServiceException(ErrorCodeConstants.USER_PASSWORD_TOO_LONG)
        if self.settings.weak_password_check_enabled:
            normalized = password.strip().lower()
            if normalized in self._weak_passwords or (
                username is not None and normalized == username.strip().lower()
            ):
                raise ServiceException(ErrorCodeConstants.USER_PASSWORD_TOO_WEAK)

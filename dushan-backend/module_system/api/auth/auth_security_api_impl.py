from __future__ import annotations

from typing import override

from fastapi import Request

from framework.starter_di.public import Inject, service
from framework.starter_security.public import PasswordEncoder
from module_system.api.auth.auth_security_api import AuthSecurityApi
from module_system.api.auth.dto.password_policy_resp_dto import PasswordPolicyRespDTO
from module_system.config.login_lock_settings import LoginLockSettings
from module_system.config.password_policy_settings import PasswordPolicySettings
from module_system.config.system_settings import SystemSettings
from module_system.controller.admin.auth.auth_cookies import AuthCookies
from module_system.controller.admin.auth.vo.auth.captcha_verification_req_vo import (
    CaptchaVerificationReqVO,
)
from module_system.dal.cache.login_lock_redis_dao import LoginLockRedisDAO
from module_system.dal.mapper.auth.system_authentication_mapper import SystemAuthenticationMapper
from module_system.service.auth.password_policy_service import PasswordPolicyService
from module_system.service.captcha.captcha_service import CaptchaService


@service(interface=AuthSecurityApi)
class AuthSecurityApiImpl(AuthSecurityApi):
    """适配系统模块的认证安全基础能力供跨模块消费。"""

    password_policy_settings: PasswordPolicySettings = Inject()
    password_policy_service: PasswordPolicyService = Inject()
    captcha_service: CaptchaService = Inject()
    login_lock_settings: LoginLockSettings = Inject()
    login_locks: LoginLockRedisDAO = Inject()
    system_settings: SystemSettings = Inject()

    def _lock_identifier(self, domain: str, account: str, client_ip: str) -> str:
        """按认证域前缀隔离锁定键，并与账号入口共享同一规范化口径。"""
        normalized_account = SystemAuthenticationMapper.normalize_username(account)
        identifier = f"{domain}:{normalized_account}"
        if self.login_lock_settings.scope == "username_ip":
            identifier += "\n" + client_ip
        return identifier

    @override
    def get_password_policy(self) -> PasswordPolicyRespDTO:
        """返回当前密码策略配置。"""
        return PasswordPolicyRespDTO(
            min_length=self.password_policy_settings.min_length,
            max_bytes=PasswordEncoder.MAX_BYTES,
        )

    @override
    def validate_new_password(self, password: str, account: str | None) -> None:
        """委托系统密码策略服务校验新密码强度。"""
        self.password_policy_service.validate_new_password(password, account)

    @override
    async def verify_captcha(self, verification: str | None, *, purpose: str = "login") -> bool:
        """委托系统验证码服务核验行为验证码。"""
        req = CaptchaVerificationReqVO(verification=verification)
        return await self.captcha_service.verification(req, purpose=purpose)

    @override
    async def check_login_lock(self, domain: str, account: str, client_ip: str) -> int:
        """查询当前账号剩余锁定秒数。"""
        if not self.login_lock_settings.enabled:
            return 0
        return await self.login_locks.remaining_seconds(
            self._lock_identifier(domain, account, client_ip)
        )

    @override
    async def record_login_failure(self, domain: str, account: str, client_ip: str) -> int:
        """累加失败次数并返回锁定秒数。"""
        if not self.login_lock_settings.enabled:
            return 0
        return await self.login_locks.record_failure(
            self._lock_identifier(domain, account, client_ip)
        )

    @override
    async def record_login_success(self, domain: str, account: str, client_ip: str) -> int:
        """登录成功后清理失败计数。"""
        if not self.login_lock_settings.enabled:
            return 0
        return await self.login_locks.record_success(
            self._lock_identifier(domain, account, client_ip)
        )

    @override
    def check_origin(self, request: Request) -> str | None:
        """复用系统允许来源白名单校验已提供的 Origin。"""
        return AuthCookies.check_origin(request, self.system_settings)

    @override
    def require_origin(self, request: Request) -> str:
        """复用系统允许来源白名单强制校验 Origin。"""
        return AuthCookies.require_origin(request, self.system_settings)

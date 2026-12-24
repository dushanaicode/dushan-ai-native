from __future__ import annotations

from typing import Protocol, runtime_checkable

from fastapi import Request

from module_system.api.auth.dto.password_policy_resp_dto import PasswordPolicyRespDTO


@runtime_checkable
class AuthSecurityApi(Protocol):
    """向其他业务模块提供密码策略、行为验证码、登录锁与 Origin 校验能力。"""

    def get_password_policy(self) -> PasswordPolicyRespDTO:
        """读取当前密码长度与字节上限策略。"""
        ...

    def validate_new_password(self, password: str, account: str | None) -> None:
        """按系统统一密码策略校验新密码。"""
        ...

    async def verify_captcha(self, verification: str | None, *, purpose: str = "login") -> bool:
        """校验并一次性消费行为验证码凭证。"""
        ...

    async def check_login_lock(self, domain: str, account: str, client_ip: str) -> int:
        """查询指定域与账号的剩余登录锁定秒数，未锁定时返回 0。"""
        ...

    async def record_login_failure(self, domain: str, account: str, client_ip: str) -> int:
        """记录一次登录失败并返回触发后的锁定秒数，未锁定时返回 0。"""
        ...

    async def record_login_success(self, domain: str, account: str, client_ip: str) -> int:
        """登录成功时清理失败计数；若并发已锁定则返回剩余锁定秒数。"""
        ...

    def check_origin(self, request: Request) -> str | None:
        """校验已提供的 Origin 请求头是否在系统允许白名单内。"""
        ...

    def require_origin(self, request: Request) -> str:
        """要求 Origin 请求头存在且在系统允许白名单内。"""
        ...

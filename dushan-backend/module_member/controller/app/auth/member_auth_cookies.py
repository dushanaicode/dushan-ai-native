from datetime import datetime, timezone

from fastapi import Response

from module_member.config.member_auth_settings import MemberAuthSettings
from module_member.controller.app.auth.vo.app_auth_login_resp_vo import AppAuthLoginRespVO
from module_member.definitions.constants.member_auth_cookie_constants import (
    MemberAuthCookieConstants,
)


class MemberAuthCookies:
    """会员端刷新令牌与社交绑定 Cookie 辅助类，路径与管理端物理隔离。"""

    @staticmethod
    def set_refresh(
        response: Response, value: AppAuthLoginRespVO, settings: MemberAuthSettings
    ) -> None:
        """写入会员刷新令牌 HttpOnly Cookie。"""
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
        response.set_cookie(
            settings.refresh_cookie_name,
            value.refresh_token,
            max_age=max(0, (value.refresh_expires_time - now) // 1000),
            httponly=True,
            secure=settings.refresh_cookie_secure,
            samesite="lax",
            path=MemberAuthCookieConstants.REFRESH_COOKIE_PATH,
        )

    @staticmethod
    def clear_refresh(response: Response, settings: MemberAuthSettings) -> None:
        """清除会员刷新令牌 HttpOnly Cookie。"""
        response.delete_cookie(
            settings.refresh_cookie_name,
            httponly=True,
            secure=settings.refresh_cookie_secure,
            samesite="lax",
            path=MemberAuthCookieConstants.REFRESH_COOKIE_PATH,
        )

    @staticmethod
    def set_social_binding(
        response: Response, binding: str, expires_in: int, settings: MemberAuthSettings
    ) -> None:
        """写入会员端社交授权绑定 HttpOnly Cookie。"""
        response.set_cookie(
            MemberAuthCookieConstants.SOCIAL_BINDING_COOKIE_NAME,
            binding,
            max_age=expires_in,
            httponly=True,
            secure=settings.refresh_cookie_secure,
            samesite="lax",
            path=MemberAuthCookieConstants.SOCIAL_BINDING_COOKIE_PATH,
        )

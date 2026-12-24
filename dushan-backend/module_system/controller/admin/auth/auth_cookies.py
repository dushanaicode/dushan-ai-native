from datetime import datetime, timezone

from fastapi import Request, Response

from framework.starter_security.public import (
    SecurityErrorCodes,
    SecurityException,
)
from module_system.config.system_settings import SystemSettings
from module_system.controller.admin.auth.vo.auth.auth_login_resp_vo import AuthLoginRespVO


class AuthCookies:
    @staticmethod
    def check_origin(request: Request, settings: SystemSettings) -> str | None:
        """校验已提供的 Origin，并返回校验后的来源。"""
        origin = request.headers.get("origin")
        if origin is not None and origin not in settings.allowed_origins:
            raise SecurityException(SecurityErrorCodes.ORIGIN, detail=origin)
        return origin

    @staticmethod
    def require_origin(request: Request, settings: SystemSettings) -> str:
        """要求 Origin 存在且属于允许来源。"""
        origin = AuthCookies.check_origin(request, settings)
        if origin is None:
            raise SecurityException(
                SecurityErrorCodes.ORIGIN,
                detail="缺少 Origin 请求头",
                message_key="system.auth.origin_missing",
            )
        return origin

    @staticmethod
    def set_refresh(response: Response, value: AuthLoginRespVO, settings: SystemSettings) -> None:
        """写入管理端刷新令牌 HttpOnly Cookie。"""
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
        response.set_cookie(
            settings.refresh_cookie_name,
            value.refresh_token,
            max_age=max(0, (value.refresh_expires_time - now) // 1000),
            httponly=True,
            secure=settings.refresh_cookie_secure,
            samesite="lax",
            path="/admin-api/system/auth",
        )

    @staticmethod
    def clear_refresh(response: Response, settings: SystemSettings) -> None:
        """清除管理端刷新令牌 HttpOnly Cookie。"""
        response.delete_cookie(
            settings.refresh_cookie_name,
            httponly=True,
            secure=settings.refresh_cookie_secure,
            samesite="lax",
            path="/admin-api/system/auth",
        )

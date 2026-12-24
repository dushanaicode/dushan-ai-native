import secrets

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.responses import RedirectResponse

from framework.common.schemas import BaseRequestVO
from framework.starter_di.public import (
    DiDependency,
)
from framework.starter_protection.public import (
    RateLimitRule,
    rate_limit,
)
from framework.starter_security.public import (
    PasswordEncoder,
    SecurityContext,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
)
from framework.starter_web.public import (
    AccessLogPolicy,
    ResponseHeaders,
    Result,
    RoutePolicy,
)
from module_system.config.password_policy_settings import PasswordPolicySettings
from module_system.config.system_settings import SystemSettings
from module_system.controller.admin.auth.auth_cookies import AuthCookies
from module_system.controller.admin.auth.vo.auth.auth_bind_mobile_req_vo import AuthBindMobileReqVO
from module_system.controller.admin.auth.vo.auth.auth_bind_mobile_sms_send_req_vo import (
    AuthBindMobileSmsSendReqVO,
)
from module_system.controller.admin.auth.vo.auth.auth_login_req_vo import AuthLoginReqVO
from module_system.controller.admin.auth.vo.auth.auth_login_resp_vo import AuthLoginRespVO
from module_system.controller.admin.auth.vo.auth.auth_password_policy_resp_vo import (
    AuthPasswordPolicyRespVO,
)
from module_system.controller.admin.auth.vo.auth.auth_permission_info_resp_vo import (
    AuthPermissionInfoRespVO,
)
from module_system.controller.admin.auth.vo.auth.auth_recovery_send_req_vo import (
    AuthRecoverySendReqVO,
)
from module_system.controller.admin.auth.vo.auth.auth_register_req_vo import AuthRegisterReqVO
from module_system.controller.admin.auth.vo.auth.auth_reset_password_req_vo import (
    AuthResetPasswordReqVO,
)
from module_system.controller.admin.auth.vo.auth.auth_sms_login_req_vo import AuthSmsLoginReqVO
from module_system.controller.admin.auth.vo.auth.auth_sms_send_req_vo import AuthSmsSendReqVO
from module_system.controller.admin.auth.vo.auth.auth_social_auth_redirect_req_vo import (
    AuthSocialAuthRedirectReqVO,
)
from module_system.controller.admin.auth.vo.auth.auth_social_login_req_vo import (
    AuthSocialLoginReqVO,
)
from module_system.controller.admin.auth.vo.auth.auth_social_provider_resp_vo import (
    AuthSocialProviderRespVO,
)
from module_system.controller.admin.auth.vo.auth.websocket_ticket_req_vo import WebSocketTicketReqVO
from module_system.definitions.constants.public_context_constants import PublicContextConstants
from module_system.definitions.enums.logger.login_log_type_enum import LoginLogTypeEnum
from module_system.service.auth.auth_admin_auth_service import AuthAdminAuthService
from module_system.service.oauth2.oauth2_token_service import OAuth2TokenService
from module_system.service.social.social_client_service import SocialClientService

auth_controller = APIRouter(prefix="/auth", tags=["System - 认证管理"])


class AuthController:
    @staticmethod
    @auth_controller.get("/social-callback", summary="接收第三方登录授权结果")
    @auth_controller.post("/social-callback", summary="接收第三方登录授权结果")
    @RoutePolicy.public()
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "system.auth.social_callback",
        rules=(RateLimitRule(algorithm="fixed", capacity=30, window_ms=60000),),
    )
    async def social_callback(
        request: Request,
        clients: SocialClientService = Depends(DiDependency(SocialClientService)),
    ) -> RedirectResponse:
        """OAuth 授权码回调：查询参数方式由第三方 GET 重定向，form_post 方式由第三方 POST 表单。

        按一次性 state 消费中转记录，只把 state 与授权码转交前端，不修改任何账号数据。
        """
        parameters = (
            request.query_params
            if request.method == "GET"
            else await request.form(max_fields=10, max_files=0)
        )
        url = await clients.relay_callback(list(parameters.multi_items()))
        return RedirectResponse(
            url,
            status_code=status.HTTP_303_SEE_OTHER,
            headers=ResponseHeaders.with_no_store({"Referrer-Policy": "no-referrer"}),
        )

    @staticmethod
    @auth_controller.get("/social-providers", summary="查询可用的第三方登录平台")
    @RoutePolicy.public(context=PublicContextConstants.AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    async def social_providers(
        clients: SocialClientService = Depends(DiDependency(SocialClientService)),
    ) -> Result[list[AuthSocialProviderRespVO]]:
        return Result.success(await clients.get_login_providers())

    @staticmethod
    @auth_controller.get("/registration-enabled", summary="查询是否开放注册")
    @RoutePolicy.public()
    @AccessLogPolicy(enabled=False)
    async def registration_enabled(
        settings: SystemSettings = Depends(DiDependency(SystemSettings)),
    ) -> Result[bool]:
        return Result.success(settings.user_register_enabled)

    @staticmethod
    @auth_controller.get("/password-policy", summary="查询登录密码规则")
    @RoutePolicy.public()
    @AccessLogPolicy(enabled=False)
    async def password_policy(
        settings: PasswordPolicySettings = Depends(DiDependency(PasswordPolicySettings)),
    ) -> Result[AuthPasswordPolicyRespVO]:
        return Result.success(
            AuthPasswordPolicyRespVO(
                min_length=settings.min_length, max_bytes=PasswordEncoder.MAX_BYTES
            )
        )

    @staticmethod
    @auth_controller.post("/login", summary="使用账号密码登录")
    @RoutePolicy.public(context=PublicContextConstants.AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "system.auth.login", rules=(RateLimitRule(algorithm="fixed", capacity=20, window_ms=60000),)
    )
    async def login(
        request: Request,
        response: Response,
        req_vo: AuthLoginReqVO,
        auth: AuthAdminAuthService = Depends(DiDependency(AuthAdminAuthService)),
        settings: SystemSettings = Depends(DiDependency(SystemSettings)),
    ) -> Result[AuthLoginRespVO]:
        value = await auth.login(req_vo)
        AuthCookies.set_refresh(response, value, settings)
        return Result.success(value)

    @staticmethod
    @auth_controller.post("/register", summary="注册账号")
    @RoutePolicy.public(context=PublicContextConstants.AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "system.auth.register",
        rules=(RateLimitRule(algorithm="fixed", capacity=5, window_ms=60000),),
    )
    async def register(
        request: Request,
        response: Response,
        req_vo: AuthRegisterReqVO,
        auth: AuthAdminAuthService = Depends(DiDependency(AuthAdminAuthService)),
        settings: SystemSettings = Depends(DiDependency(SystemSettings)),
    ) -> Result[AuthLoginRespVO]:
        value = await auth.register(req_vo)
        AuthCookies.set_refresh(response, value, settings)
        return Result.success(value)

    @staticmethod
    @auth_controller.post("/sms-login", summary="使用短信验证码登录")
    @RoutePolicy.public(context=PublicContextConstants.AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "system.auth.sms_login",
        rules=(RateLimitRule(algorithm="fixed", capacity=5, window_ms=60000),),
    )
    async def sms_login(
        request: Request,
        response: Response,
        req_vo: AuthSmsLoginReqVO,
        auth: AuthAdminAuthService = Depends(DiDependency(AuthAdminAuthService)),
        settings: SystemSettings = Depends(DiDependency(SystemSettings)),
    ) -> Result[AuthLoginRespVO]:
        value = await auth.sms_login(req_vo)
        AuthCookies.set_refresh(response, value, settings)
        return Result.success(value)

    @staticmethod
    @auth_controller.post("/social-login", summary="使用第三方账号登录")
    @RoutePolicy.public(context=PublicContextConstants.SOCIAL_LOGIN)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "system.auth.social_login",
        rules=(RateLimitRule(algorithm="fixed", capacity=5, window_ms=60000),),
    )
    async def social_login(
        request: Request,
        response: Response,
        req_vo: AuthSocialLoginReqVO,
        auth: AuthAdminAuthService = Depends(DiDependency(AuthAdminAuthService)),
        settings: SystemSettings = Depends(DiDependency(SystemSettings)),
    ) -> Result[AuthLoginRespVO]:
        value = await auth.social_login(req_vo)
        AuthCookies.set_refresh(response, value, settings)
        return Result.success(value)

    @staticmethod
    @auth_controller.post("/send-sms-code", summary="发送短信验证码")
    @RoutePolicy.public(context=PublicContextConstants.AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "system.auth.send_sms_code",
        rules=(RateLimitRule(algorithm="fixed", capacity=5, window_ms=60000),),
    )
    async def send_sms_code(
        request: Request,
        req_vo: AuthSmsSendReqVO,
        auth: AuthAdminAuthService = Depends(DiDependency(AuthAdminAuthService)),
    ) -> Result[int]:
        length = await auth.send_sms_code(req_vo)
        return Result.success(length)

    @staticmethod
    @auth_controller.post("/send-password-reset-code", summary="发送重置密码验证码")
    @RoutePolicy.public(context=PublicContextConstants.AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "system.auth.send_reset_code",
        rules=(RateLimitRule(algorithm="fixed", capacity=5, window_ms=60000),),
    )
    async def send_recovery_code(
        request: Request,
        req_vo: AuthRecoverySendReqVO,
        auth: AuthAdminAuthService = Depends(DiDependency(AuthAdminAuthService)),
    ) -> Result[int]:
        return Result.success(await auth.send_recovery_code(req_vo))

    @staticmethod
    @auth_controller.post("/reset-password", summary="重置登录密码")
    @RoutePolicy.public(context=PublicContextConstants.AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "system.auth.reset_password",
        rules=(RateLimitRule(algorithm="fixed", capacity=5, window_ms=60000),),
    )
    async def reset_password(
        request: Request,
        req_vo: AuthResetPasswordReqVO,
        auth: AuthAdminAuthService = Depends(DiDependency(AuthAdminAuthService)),
    ) -> Result[bool]:
        await auth.reset_password(req_vo)
        return Result.success(True)

    @staticmethod
    @auth_controller.post("/refresh-token", summary="续期登录凭证")
    @RoutePolicy.public()
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "system.auth.refresh_token",
        rules=(RateLimitRule(algorithm="fixed", capacity=30, window_ms=60000),),
    )
    async def refresh_token(
        request: Request,
        response: Response,
        auth: AuthAdminAuthService = Depends(DiDependency(AuthAdminAuthService)),
        settings: SystemSettings = Depends(DiDependency(SystemSettings)),
        credentials: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False)),
    ) -> Result[AuthLoginRespVO]:
        """校验请求来源，并核对原访问令牌与刷新 Cookie 属于同一会话族后再轮换登录凭据。"""
        AuthCookies.require_origin(request, settings)
        secret = request.cookies.get(settings.refresh_cookie_name)
        if secret is None:
            raise SecurityException(SecurityErrorCodes.MISSING)
        if credentials is None:
            if "authorization" in request.headers:
                raise SecurityException(SecurityErrorCodes.INVALID)
            raise SecurityException(SecurityErrorCodes.MISSING)
        value = await auth.refresh_token(
            secret, settings.default_client_id, access_token=credentials.credentials
        )
        AuthCookies.set_refresh(response, value, settings)
        return Result.success(value)

    @staticmethod
    @auth_controller.post("/logout", summary="退出登录")
    @RoutePolicy.public()
    @AccessLogPolicy(enabled=False)
    async def logout(
        request: Request,
        response: Response,
        auth: AuthAdminAuthService = Depends(DiDependency(AuthAdminAuthService)),
        settings: SystemSettings = Depends(DiDependency(SystemSettings)),
        credentials: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False)),
    ) -> Result[bool]:
        """核对并注销已有 Bearer 与刷新 Cookie 对应会话族并清除刷新 Cookie，允许无凭据重复登出。"""
        raw_refresh_token = request.cookies.get(settings.refresh_cookie_name)
        refresh_token = raw_refresh_token if raw_refresh_token else None
        if settings.refresh_cookie_name in request.cookies:
            AuthCookies.require_origin(request, settings)
        else:
            AuthCookies.check_origin(request, settings)
        access_token = None if credentials is None else credentials.credentials
        if access_token is not None and refresh_token is not None:
            await auth.logout_session(
                access_token, refresh_token, LoginLogTypeEnum.LOGOUT_SELF.code
            )
        elif access_token is not None:
            await auth.logout(access_token, LoginLogTypeEnum.LOGOUT_SELF.code)
        elif refresh_token is not None:
            await auth.logout_by_refresh_token(refresh_token, LoginLogTypeEnum.LOGOUT_SELF.code)
        AuthCookies.clear_refresh(response, settings)
        return Result.success(True)

    @staticmethod
    @auth_controller.get("/get-permission-info", summary="获取当前用户的权限信息")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT)
    async def get_permission_info(
        auth: AuthAdminAuthService = Depends(DiDependency(AuthAdminAuthService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[AuthPermissionInfoRespVO]:
        return Result.success(await auth.get_permission_info(int(security.require().account_id)))

    @staticmethod
    @auth_controller.get("/codes", summary="获取当前用户的权限标识列表")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT)
    async def get_codes(
        auth: AuthAdminAuthService = Depends(DiDependency(AuthAdminAuthService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[list[str]]:
        info = await auth.get_permission_info(int(security.require().account_id))
        return Result.success(info.permissions)

    @staticmethod
    @auth_controller.post("/send-bind-mobile-code", summary="发送绑定手机号的验证码")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "system.auth.send_bind_mobile_code",
        rules=(RateLimitRule(algorithm="fixed", capacity=5, window_ms=60000),),
    )
    async def send_bind_mobile_code(
        request: Request,
        req_vo: AuthBindMobileSmsSendReqVO,
        auth: AuthAdminAuthService = Depends(DiDependency(AuthAdminAuthService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[int]:
        return Result.success(
            await auth.send_bind_mobile_code(int(security.require().account_id), req_vo)
        )

    @staticmethod
    @auth_controller.post("/bind-mobile", summary="绑定手机号")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT)
    async def bind_mobile(
        req_vo: AuthBindMobileReqVO,
        auth: AuthAdminAuthService = Depends(DiDependency(AuthAdminAuthService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[bool]:
        await auth.bind_mobile(int(security.require().account_id), req_vo)
        return Result.success(True)

    @staticmethod
    @auth_controller.post("/social-auth-redirect", summary="获取第三方登录授权地址")
    @RoutePolicy.public(context=PublicContextConstants.AUTHENTICATION)
    @rate_limit(
        "system.auth.social_auth_redirect",
        rules=(RateLimitRule(algorithm="fixed", capacity=20, window_ms=60000),),
    )
    async def social_auth_redirect(
        request: Request,
        response: Response,
        req_vo: AuthSocialAuthRedirectReqVO = Query(),
        clients: SocialClientService = Depends(DiDependency(SocialClientService)),
        settings: SystemSettings = Depends(DiDependency(SystemSettings)),
    ) -> Result[str | None]:
        binding = secrets.token_urlsafe(48)
        authorization = await clients.get_authorize_url(
            req_vo.type, 2, req_vo.redirect_uri, binding=binding
        )
        response.set_cookie(
            "system_social_binding",
            binding,
            max_age=authorization.expires_in,
            httponly=True,
            secure=settings.refresh_cookie_secure,
            samesite="lax",
            path="/admin-api/system",
        )
        return Result.success(authorization.url)

    @staticmethod
    @auth_controller.post("/websocket-ticket", summary="获取实时连接凭证")
    @RoutePolicy(domain="admin", realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def websocket_ticket(
        body: WebSocketTicketReqVO,
        response: Response,
        _query: BaseRequestVO = Query(),
        tokens: OAuth2TokenService = Depends(DiDependency(OAuth2TokenService)),
    ) -> Result[str]:
        response.headers.update(ResponseHeaders.with_no_store())
        return Result.success(await tokens.create_socket_ticket(body.audience))

import secrets

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.responses import RedirectResponse

from framework.starter_di.public import DiDependency
from framework.starter_protection.public import RateLimitRule, rate_limit
from framework.starter_security.public import (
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
from module_member.config.member_auth_settings import MemberAuthSettings
from module_member.controller.app.auth.member_auth_cookies import MemberAuthCookies
from module_member.controller.app.auth.vo.app_auth_login_req_vo import AppAuthLoginReqVO
from module_member.controller.app.auth.vo.app_auth_login_resp_vo import AppAuthLoginRespVO
from module_member.controller.app.auth.vo.app_auth_member_sms_send_req_vo import (
    AppAuthMemberSmsSendReqVO,
)
from module_member.controller.app.auth.vo.app_auth_password_policy_resp_vo import (
    AppAuthPasswordPolicyRespVO,
)
from module_member.controller.app.auth.vo.app_auth_sms_login_req_vo import AppAuthSmsLoginReqVO
from module_member.controller.app.auth.vo.app_auth_sms_send_req_vo import AppAuthSmsSendReqVO
from module_member.controller.app.auth.vo.app_auth_sms_validate_req_vo import (
    AppAuthSmsValidateReqVO,
)
from module_member.controller.app.auth.vo.app_auth_social_auth_redirect_req_vo import (
    AppAuthSocialAuthRedirectReqVO,
)
from module_member.controller.app.auth.vo.app_auth_social_login_req_vo import (
    AppAuthSocialLoginReqVO,
)
from module_member.controller.app.auth.vo.app_auth_social_provider_resp_vo import (
    AppAuthSocialProviderRespVO,
)
from module_member.controller.app.auth.vo.app_auth_weixin_jsapi_signature_req_vo import (
    AppAuthWeixinJsapiSignatureReqVO,
)
from module_member.controller.app.auth.vo.app_auth_weixin_jsapi_signature_resp_vo import (
    AppAuthWeixinJsapiSignatureRespVO,
)
from module_member.service.auth.member_auth_service import MemberAuthService
from module_system.api.auth.auth_security_api import AuthSecurityApi
from module_system.definitions.constants.public_context_constants import PublicContextConstants
from module_system.definitions.enums.logger.login_log_type_enum import LoginLogTypeEnum

app_member_auth_controller = APIRouter(prefix="/auth", tags=["用户 App - 会员认证"])


class AppMemberAuthController:
    """用户 App 端会员认证控制器。"""

    @staticmethod
    @app_member_auth_controller.get("/password-policy", summary="获取会员密码策略")
    @RoutePolicy.public()
    @AccessLogPolicy(enabled=False)
    async def password_policy(
        auth: MemberAuthService = Depends(DiDependency(MemberAuthService)),
    ) -> Result[AppAuthPasswordPolicyRespVO]:
        """返回系统统一的密码长度与字节上限策略。"""
        return Result.success(auth.get_password_policy())

    @staticmethod
    @app_member_auth_controller.get("/social-providers", summary="获取会员可用社交登录渠道")
    @RoutePolicy.public(context=PublicContextConstants.MEMBER_AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    async def social_providers(
        auth: MemberAuthService = Depends(DiDependency(MemberAuthService)),
    ) -> Result[list[AppAuthSocialProviderRespVO]]:
        """返回已启用的会员端浏览器社交登录渠道列表。"""
        return Result.success(await auth.get_social_providers())

    @staticmethod
    @app_member_auth_controller.post("/login", summary="使用手机与密码登录")
    @RoutePolicy.public(context=PublicContextConstants.MEMBER_AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "member.auth.login",
        rules=(RateLimitRule(algorithm="fixed", capacity=20, window_ms=60000),),
    )
    async def login(
        request: Request,
        response: Response,
        req_vo: AppAuthLoginReqVO,
        auth: MemberAuthService = Depends(DiDependency(MemberAuthService)),
        settings: MemberAuthSettings = Depends(DiDependency(MemberAuthSettings)),
    ) -> Result[AppAuthLoginRespVO]:
        """使用手机号和密码登录会员端，并通过 HttpOnly Cookie 下发刷新令牌。"""
        value = await auth.login(req_vo)
        MemberAuthCookies.set_refresh(response, value, settings)
        return Result.success(value)

    @staticmethod
    @app_member_auth_controller.post("/sms-login", summary="使用手机短信验证码登录")
    @RoutePolicy.public(context=PublicContextConstants.MEMBER_AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "member.auth.sms_login",
        rules=(RateLimitRule(algorithm="fixed", capacity=5, window_ms=60000),),
    )
    async def sms_login(
        request: Request,
        response: Response,
        req_vo: AppAuthSmsLoginReqVO,
        auth: MemberAuthService = Depends(DiDependency(MemberAuthService)),
        settings: MemberAuthSettings = Depends(DiDependency(MemberAuthSettings)),
    ) -> Result[AppAuthLoginRespVO]:
        """消费短信验证码登录；手机号未注册时自动建号。"""
        value = await auth.sms_login(req_vo)
        MemberAuthCookies.set_refresh(response, value, settings)
        return Result.success(value)

    @staticmethod
    @app_member_auth_controller.post("/send-sms-code", summary="发送会员匿名短信验证码")
    @RoutePolicy.public(context=PublicContextConstants.MEMBER_AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "member.auth.send_sms_code",
        rules=(RateLimitRule(algorithm="fixed", capacity=5, window_ms=60000),),
    )
    async def send_sms_code(
        request: Request,
        req_vo: AppAuthSmsSendReqVO,
        auth: MemberAuthService = Depends(DiDependency(MemberAuthService)),
    ) -> Result[int]:
        """匿名入口发送短信验证码，仅允许会员登录与忘记密码场景。"""
        return Result.success(await auth.send_sms_code(req_vo))

    @staticmethod
    @app_member_auth_controller.post("/send-member-sms-code", summary="发送已登录会员短信验证码")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "member.auth.send_member_sms_code",
        rules=(RateLimitRule(algorithm="fixed", capacity=5, window_ms=60000),),
    )
    async def send_member_sms_code(
        request: Request,
        req_vo: AppAuthMemberSmsSendReqVO,
        auth: MemberAuthService = Depends(DiDependency(MemberAuthService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[int]:
        """已登录会员发送短信验证码，仅允许修改手机与修改密码场景。"""
        return Result.success(
            await auth.send_member_sms_code(int(security.require().account_id), req_vo)
        )

    @staticmethod
    @app_member_auth_controller.post("/validate-sms-code", summary="校验会员短信验证码")
    @RoutePolicy.public(context=PublicContextConstants.MEMBER_AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "member.auth.validate_sms_code",
        rules=(RateLimitRule(algorithm="fixed", capacity=10, window_ms=60000),),
    )
    async def validate_sms_code(
        request: Request,
        req_vo: AppAuthSmsValidateReqVO,
        auth: MemberAuthService = Depends(DiDependency(MemberAuthService)),
    ) -> Result[bool]:
        """仅校验会员短信验证码是否有效，不消费验证码。"""
        await auth.validate_sms_code(req_vo)
        return Result.success(True)

    @staticmethod
    @app_member_auth_controller.post("/refresh-token", summary="刷新会员访问令牌")
    @RoutePolicy.public()
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "member.auth.refresh_token",
        rules=(RateLimitRule(algorithm="fixed", capacity=30, window_ms=60000),),
    )
    async def refresh_token(
        request: Request,
        response: Response,
        auth: MemberAuthService = Depends(DiDependency(MemberAuthService)),
        auth_security: AuthSecurityApi = Depends(DiDependency(AuthSecurityApi)),
        settings: MemberAuthSettings = Depends(DiDependency(MemberAuthSettings)),
    ) -> Result[AppAuthLoginRespVO]:
        """校验 Origin 后仅凭会员刷新 Cookie 轮换访问与刷新令牌。"""
        auth_security.require_origin(request)
        secret = request.cookies.get(settings.refresh_cookie_name)
        if secret is None:
            raise SecurityException(SecurityErrorCodes.MISSING)
        value = await auth.refresh_token(secret)
        MemberAuthCookies.set_refresh(response, value, settings)
        return Result.success(value)

    @staticmethod
    @app_member_auth_controller.post("/logout", summary="会员登出")
    @RoutePolicy.public()
    @AccessLogPolicy(enabled=False)
    async def logout(
        request: Request,
        response: Response,
        auth: MemberAuthService = Depends(DiDependency(MemberAuthService)),
        auth_security: AuthSecurityApi = Depends(DiDependency(AuthSecurityApi)),
        settings: MemberAuthSettings = Depends(DiDependency(MemberAuthSettings)),
        credentials: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False)),
    ) -> Result[bool]:
        """核对并注销会员 Bearer 与刷新 Cookie 对应会话族并清除会员刷新 Cookie。"""
        raw_refresh_token = request.cookies.get(settings.refresh_cookie_name)
        refresh_token = raw_refresh_token if raw_refresh_token else None
        if settings.refresh_cookie_name in request.cookies:
            auth_security.require_origin(request)
        else:
            auth_security.check_origin(request)
        access_token = None if credentials is None else credentials.credentials
        if access_token is not None or refresh_token is not None:
            await auth.logout_session(
                access_token, refresh_token, LoginLogTypeEnum.LOGOUT_SELF.code
            )
        MemberAuthCookies.clear_refresh(response, settings)
        return Result.success(True)

    @staticmethod
    @app_member_auth_controller.post("/social-auth-redirect", summary="发起会员社交授权跳转")
    @RoutePolicy.public(context=PublicContextConstants.MEMBER_AUTHENTICATION)
    @rate_limit(
        "member.auth.social_auth_redirect",
        rules=(RateLimitRule(algorithm="fixed", capacity=20, window_ms=60000),),
    )
    async def social_auth_redirect(
        request: Request,
        response: Response,
        req_vo: AppAuthSocialAuthRedirectReqVO = Query(),
        auth: MemberAuthService = Depends(DiDependency(MemberAuthService)),
        settings: MemberAuthSettings = Depends(DiDependency(MemberAuthSettings)),
    ) -> Result[str]:
        """生成会员端社交授权跳转链接并写入 member_social_binding 绑定 Cookie。"""
        binding = secrets.token_urlsafe(48)
        authorization = await auth.get_social_authorize_url(
            req_vo.type, req_vo.redirect_uri, binding=binding
        )
        MemberAuthCookies.set_social_binding(response, binding, authorization.expires_in, settings)
        return Result.success(authorization.url)

    @staticmethod
    @app_member_auth_controller.get("/social-callback", summary="接收会员社交回调（GET）")
    @app_member_auth_controller.post("/social-callback", summary="接收会员社交回调（POST）")
    @RoutePolicy.public()
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "member.auth.social_callback",
        rules=(RateLimitRule(algorithm="fixed", capacity=30, window_ms=60000),),
    )
    async def social_callback(
        request: Request,
        auth: MemberAuthService = Depends(DiDependency(MemberAuthService)),
    ) -> RedirectResponse:
        """消费一次性 state 中转记录并重定向至前端回调页，不修改任何账号状态。"""
        parameters = (
            request.query_params
            if request.method == "GET"
            else await request.form(max_fields=10, max_files=0)
        )
        url = await auth.relay_social_callback(list(parameters.multi_items()))
        return RedirectResponse(
            url,
            status_code=status.HTTP_303_SEE_OTHER,
            headers=ResponseHeaders.with_no_store({"Referrer-Policy": "no-referrer"}),
        )

    @staticmethod
    @app_member_auth_controller.post("/social-login", summary="使用社交账号快捷登录")
    @RoutePolicy.public(context=PublicContextConstants.MEMBER_SOCIAL_LOGIN)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "member.auth.social_login",
        rules=(RateLimitRule(algorithm="fixed", capacity=5, window_ms=60000),),
    )
    async def social_login(
        request: Request,
        response: Response,
        req_vo: AppAuthSocialLoginReqVO,
        auth: MemberAuthService = Depends(DiDependency(MemberAuthService)),
        settings: MemberAuthSettings = Depends(DiDependency(MemberAuthSettings)),
    ) -> Result[AppAuthLoginRespVO]:
        """基于 member_social_binding 与一次性 state 完成社交登录，未绑定时自动建号。"""
        value = await auth.social_login(req_vo)
        MemberAuthCookies.set_refresh(response, value, settings)
        return Result.success(value)

    @staticmethod
    @app_member_auth_controller.post(
        "/create-weixin-jsapi-signature", summary="创建微信公众号 JSAPI 签名"
    )
    @RoutePolicy.public(context=PublicContextConstants.MEMBER_AUTHENTICATION)
    @rate_limit(
        "member.auth.weixin_jsapi_signature",
        rules=(RateLimitRule(algorithm="fixed", capacity=20, window_ms=60000),),
    )
    async def create_weixin_jsapi_signature(
        request: Request,
        req_vo: AppAuthWeixinJsapiSignatureReqVO = Query(),
        auth: MemberAuthService = Depends(DiDependency(MemberAuthService)),
    ) -> Result[AppAuthWeixinJsapiSignatureRespVO]:
        """校验页面 URL 后生成会员端微信公众号 JSAPI 签名。"""
        return Result.success(await auth.create_weixin_jsapi_signature(req_vo.url))

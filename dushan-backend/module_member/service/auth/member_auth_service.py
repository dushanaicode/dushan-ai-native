from __future__ import annotations

from typing import Protocol, runtime_checkable

from framework.starter_auth.public import AuthorizationRequest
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
from module_member.controller.app.auth.vo.app_auth_social_login_req_vo import (
    AppAuthSocialLoginReqVO,
)
from module_member.controller.app.auth.vo.app_auth_social_provider_resp_vo import (
    AppAuthSocialProviderRespVO,
)
from module_member.controller.app.auth.vo.app_auth_weixin_jsapi_signature_resp_vo import (
    AppAuthWeixinJsapiSignatureRespVO,
)


@runtime_checkable
class MemberAuthService(Protocol):
    """App 端会员认证服务接口。"""

    def get_password_policy(self) -> AppAuthPasswordPolicyRespVO:
        """读取系统统一的密码长度与字节上限策略。"""
        ...

    async def get_social_providers(self) -> list[AppAuthSocialProviderRespVO]:
        """获取已启用的会员浏览器社交登录渠道列表。"""
        ...

    async def login(self, req_vo: AppAuthLoginReqVO) -> AppAuthLoginRespVO:
        """手机号 + 密码登录。"""
        ...

    async def sms_login(self, req_vo: AppAuthSmsLoginReqVO) -> AppAuthLoginRespVO:
        """手机号 + 短信验证码登录，未注册时自动建号。"""
        ...

    async def send_sms_code(self, req_vo: AppAuthSmsSendReqVO) -> int:
        """匿名发送会员短信验证码（仅登录与忘记密码场景）。"""
        ...

    async def send_member_sms_code(self, user_id: int, req_vo: AppAuthMemberSmsSendReqVO) -> int:
        """已登录会员发送短信验证码（仅修改手机与修改密码场景）。"""
        ...

    async def validate_sms_code(self, req_vo: AppAuthSmsValidateReqVO) -> None:
        """校验会员短信验证码有效性（不消费）。"""
        ...

    async def get_social_authorize_url(
        self, social_type: int, redirect_uri: str, *, binding: str
    ) -> AuthorizationRequest:
        """生成会员端社交授权跳转请求。"""
        ...

    async def relay_social_callback(self, parameters: list[tuple[str, str]]) -> str:
        """消费一次性 state 中转记录并生成前端回调地址。"""
        ...

    async def social_login(self, req_vo: AppAuthSocialLoginReqVO) -> AppAuthLoginRespVO:
        """浏览器 OAuth 社交快捷登录，未绑定时自动建号并绑定。"""
        ...

    async def refresh_token(
        self, refresh_token: str, client_id: str | None = None
    ) -> AppAuthLoginRespVO:
        """按会员域轮换刷新令牌并返回新凭据。"""
        ...

    async def logout(self, token: str, log_type: int) -> None:
        """按会员访问令牌注销对应会话族。"""
        ...

    async def logout_by_refresh_token(self, refresh_token: str, log_type: int) -> None:
        """按会员刷新令牌注销对应会话族。"""
        ...

    async def logout_session(
        self, access_token: str | None, refresh_token: str | None, log_type: int
    ) -> None:
        """核对并注销当前请求携带的会员访问令牌与刷新令牌对应会话族。"""
        ...

    async def create_weixin_jsapi_signature(self, url: str) -> AppAuthWeixinJsapiSignatureRespVO:
        """生成微信公众号 JSAPI 签名。"""
        ...

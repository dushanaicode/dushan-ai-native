from __future__ import annotations

from typing import override

from framework.starter_di.public import service
from module_system.spi.auth.request_access_exemption_provider import (
    RequestAccessExemptionProvider,
)


@service(providers=[RequestAccessExemptionProvider])
class MemberRequestAccessExemptionProvider(RequestAccessExemptionProvider):
    """登记会员端公开认证 POST 端点，避免携带管理端只读令牌时被误拦截。"""

    EXEMPT_REQUESTS = frozenset(
        {
            ("POST", "/app-api/member/auth/login"),
            ("POST", "/app-api/member/auth/sms-login"),
            ("POST", "/app-api/member/auth/send-sms-code"),
            ("POST", "/app-api/member/auth/validate-sms-code"),
            ("POST", "/app-api/member/auth/refresh-token"),
            ("POST", "/app-api/member/auth/logout"),
            ("POST", "/app-api/member/auth/social-auth-redirect"),
            ("POST", "/app-api/member/auth/social-callback"),
            ("POST", "/app-api/member/auth/social-login"),
            ("POST", "/app-api/member/auth/create-weixin-jsapi-signature"),
        }
    )

    @override
    def exempt_requests(self) -> frozenset[tuple[str, str]]:
        """返回会员公开认证 POST 路径白名单。"""
        return self.EXEMPT_REQUESTS

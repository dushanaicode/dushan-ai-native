from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import override

from fastapi import Request

from framework.starter_di.public import Inject, service
from framework.starter_security.public import (
    PublicRequestContextProvider,
    SecurityErrorCodes,
    SecurityException,
)
from module_system.config.system_settings import SystemSettings
from module_system.controller.admin.auth.auth_cookies import AuthCookies
from module_system.definitions.constants.public_context_constants import PublicContextConstants
from module_system.framework.sms.sms_callback_token import SmsCallbackToken
from module_system.service.workload.system_workload_service import SystemWorkloadService


@service(interface=PublicRequestContextProvider)
class SystemPublicRequestContextProvider(PublicRequestContextProvider):
    settings: SystemSettings = Inject()
    workloads: SystemWorkloadService = Inject()

    @override
    def validate(self, name: str) -> None:
        if name not in PublicContextConstants.NAMES:
            raise ValueError(f"未登记的公开上下文：{name}")

    @override
    def parameters(self, name: str) -> tuple[dict, ...]:
        self.validate(name)
        if name in {
            PublicContextConstants.AUTHENTICATION,
            PublicContextConstants.MEMBER_AUTHENTICATION,
        }:
            return ()
        if name == PublicContextConstants.SMS_CALLBACK:
            return (
                {
                    "in": "query",
                    "name": "token",
                    "required": True,
                    "schema": {"type": "string", "maxLength": 91},
                },
            )
        cookie_name = (
            "member_social_binding"
            if name == PublicContextConstants.MEMBER_SOCIAL_LOGIN
            else "system_social_binding"
        )
        return (
            {
                "in": "cookie",
                "name": cookie_name,
                "required": True,
                "schema": {"type": "string"},
            },
        )

    @override
    @asynccontextmanager
    async def enter(self, request: Request, name: str) -> AsyncIterator[None]:
        self.validate(name)
        channel_id = None
        if name in {
            PublicContextConstants.AUTHENTICATION,
            PublicContextConstants.MEMBER_AUTHENTICATION,
        }:
            AuthCookies.check_origin(request, self.settings)
            capability = (
                "member.auth"
                if name == PublicContextConstants.MEMBER_AUTHENTICATION
                else "system.auth"
            )
        elif name in {
            PublicContextConstants.SOCIAL_LOGIN,
            PublicContextConstants.MEMBER_SOCIAL_LOGIN,
        }:
            AuthCookies.check_origin(request, self.settings)
            is_member = name == PublicContextConstants.MEMBER_SOCIAL_LOGIN
            cookie_name = "member_social_binding" if is_member else "system_social_binding"
            binding = request.cookies.get(cookie_name)
            if binding is None or not 32 <= len(binding) <= 1024:
                raise SecurityException(SecurityErrorCodes.INVALID)
            # 一次性 state 和浏览器绑定由 AuthService.complete 验证。
            capability = "member.auth" if is_member else "system.auth"
        elif name == PublicContextConstants.SMS_CALLBACK:
            tokens = request.query_params.getlist("token")
            if len(tokens) != 1 or set(request.query_params) != {"token"}:
                raise SecurityException(SecurityErrorCodes.INVALID)
            channel_id = SmsCallbackToken.verify(self.settings.sms_callback_token, tokens[0])
            capability = "system.sms.send"
        else:
            raise ValueError(f"未登记的公开上下文：{name}")
        async with self.workloads.scope(capability):
            if channel_id is not None:
                request.state.sms_callback_channel_id = channel_id
            try:
                yield
            finally:
                if channel_id is not None:
                    request.scope["state"].pop("sms_callback_channel_id")

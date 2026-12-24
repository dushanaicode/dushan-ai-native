"""G1-07 回归：刷新令牌、社交登录跳转与回调及 OAuth2 open 校验/撤销接口限流。"""

import inspect
from collections import defaultdict
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, Request, Response

from fixtures.config_factory import ConfigFactory
from framework.starter_protection.config.protection_settings import ProtectionSettings
from framework.starter_protection.definitions.constants.protection_error_codes import (
    ProtectionErrorCodes as Codes,
)
from framework.starter_protection.exception.protection_exception import ProtectionException
from framework.starter_protection.ratelimiter.rate_limit_result import RateLimitResult
from framework.starter_protection.ratelimiter.rate_limit_rule import RateLimitRule
from framework.starter_web.context.request_context import RequestContext
from module_system.controller.admin.auth.auth_controller import AuthController
from module_system.controller.admin.oauth2.oauth2_open_controller import Oauth2OpenController

pytestmark = pytest.mark.unit

SYSTEM_PUBLIC_RATE_LIMITS = [
    (AuthController.refresh_token, "system.auth.refresh_token", 30),
    (AuthController.social_auth_redirect, "system.auth.social_auth_redirect", 20),
    (AuthController.social_callback, "system.auth.social_callback", 30),
    (Oauth2OpenController.post_access_token, "system.oauth2.open.token", 20),
    (Oauth2OpenController.check_token, "system.oauth2.open.check_token", 60),
    (Oauth2OpenController.revoke_token, "system.oauth2.open.revoke_token", 20),
]


def _required_arguments(endpoint, request):
    arguments = {
        name: None
        for name, parameter in inspect.signature(endpoint).parameters.items()
        if parameter.default is inspect.Parameter.empty
    }
    if "request" in inspect.signature(endpoint).parameters:
        arguments["request"] = request
    return arguments


@pytest.mark.parametrize("endpoint, operation, capacity", SYSTEM_PUBLIC_RATE_LIMITS)
async def test_system_public_endpoints_limit_by_client_ip_before_business(
    endpoint, operation, capacity
):
    values = ConfigFactory.values()["config"]["models"]["protection"]
    rule = RateLimitRule(algorithm="fixed", capacity=capacity, window_ms=60000)
    settings = ProtectionSettings.model_validate(values)
    acquire = AsyncMock(return_value=RateLimitResult("rejected", retry_after_ms=1000))
    app = FastAPI()
    app.state.protection = SimpleNamespace(
        settings=settings, rate_limiter=SimpleNamespace(acquire=acquire)
    )
    request = Request({"type": "http", "app": app, "headers": []})
    arguments = _required_arguments(endpoint, request)
    with (
        RequestContext.bind(request, "system-rate-test", "198.51.100.40"),
        pytest.raises(ProtectionException) as caught,
    ):
        await endpoint(**arguments)
    assert caught.value.error_code is Codes.RATE_LIMITED
    acquire.assert_awaited_once()
    name, subject, parameters = acquire.call_args.args
    assert name == operation
    assert (subject.kind, subject.identifier, parameters) == ("client_ip", "198.51.100.40", {})
    assert acquire.call_args.kwargs["rule"] == rule


async def test_social_auth_redirect_enforces_capacity_in_memory_without_redis():
    counts = defaultdict(int)

    async def acquire(operation, subject, values, *, rule):
        key = (operation, subject.kind, subject.identifier)
        if counts[key] >= rule.capacity:
            return RateLimitResult("rejected", retry_after_ms=rule.window_ms)
        counts[key] += 1
        return RateLimitResult("acquired")

    settings = ProtectionSettings.model_validate(
        ConfigFactory.values()["config"]["models"]["protection"]
    )
    app = FastAPI()
    app.state.protection = SimpleNamespace(
        settings=settings, rate_limiter=SimpleNamespace(acquire=acquire)
    )
    request = Request({"type": "http", "app": app, "headers": []})
    clients = SimpleNamespace(
        get_authorize_url=AsyncMock(
            return_value=SimpleNamespace(url="https://idp.example/auth", expires_in=300)
        )
    )
    sys_settings = SimpleNamespace(refresh_cookie_secure=True)
    req_vo = SimpleNamespace(type=10, redirect_uri="https://admin.example/cb")

    with RequestContext.bind(request, "redirect-burst", "198.51.100.41"):
        for _ in range(20):
            result = await AuthController.social_auth_redirect(
                request=request,
                response=Response(),
                req_vo=req_vo,
                clients=clients,
                settings=sys_settings,
            )
            assert result.data == "https://idp.example/auth"
        with pytest.raises(ProtectionException) as blocked:
            await AuthController.social_auth_redirect(
                request=request,
                response=Response(),
                req_vo=req_vo,
                clients=clients,
                settings=sys_settings,
            )
        assert blocked.value.error_code is Codes.RATE_LIMITED
    assert clients.get_authorize_url.await_count == 20

from starlette._utils import get_route_path
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from framework.starter_di.exception.di_exception import DiException
from framework.starter_web.response.middleware_result import MiddlewareResult


class DiContextMiddleware:
    """纯 ASGI 执行边界覆盖完整响应、流和 WebSocket，不在返回 Response 时提前退出。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        application = scope["app"].state.application_context
        if application is None or not application.settings.automatic_context_binding:
            await self.app(scope, receive, send)
            return
        try:
            binding = application.reserve_execution()
        except DiException as error:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1013})
            else:
                # 容器尚未就绪时不能解析依赖，使用应用已发布的翻译器并保持关闭调试详情。
                translator = scope["app"].state.bootstrap.middleware_result.translator
                response = MiddlewareResult(translator).error_response(
                    error.error_code,
                    exc=error,
                    accept_language=Headers(scope=scope).get("accept-language"),
                )
                if get_route_path(scope) == "/health":
                    response.status_code = 503
                await response(scope, receive, send)
            return
        try:
            with application.activate(binding):
                await self.app(scope, receive, send)
        finally:
            application.release_execution(binding)

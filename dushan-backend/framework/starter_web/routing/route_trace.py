from starlette.types import ASGIApp, Receive, Scope, Send


class RouteTrace:
    """为原生 Starlette Route/Mount 保存已匹配模板，不读取原始 URL。"""

    STATE_KEY = "web_route_template"
    UNMATCHED = "<unmatched>"

    def __init__(self, app: ASGIApp, path: str) -> None:
        self.app = app
        self.path = path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope.setdefault("state", {})[self.STATE_KEY] = self.path
        await self.app(scope, receive, send)

    @classmethod
    def resolve_template(cls, scope: Scope) -> str:
        """提取已匹配的路由模板；未匹配返回固定标记，不回退到原始请求路径。"""
        state = scope["state"] if "state" in scope else None
        if isinstance(state, dict) and cls.STATE_KEY in state:
            template = state[cls.STATE_KEY]
            if isinstance(template, str) and template:
                return template
        route = scope["route"] if "route" in scope else None
        if route is not None:
            path = route.path
            if isinstance(path, str) and path:
                return path
        return cls.UNMATCHED

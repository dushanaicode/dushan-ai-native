from framework.starter_ai.core.middleware.ai_middleware import AiMiddleware
from framework.starter_ai.model.step import Step


class AiMiddlewareChain:
    def __init__(self, middlewares: tuple[AiMiddleware, ...]) -> None:
        self._middlewares = middlewares

    async def run_before_model(self, step: Step) -> None:
        for middleware in self._middlewares:
            await middleware.before_model(step)

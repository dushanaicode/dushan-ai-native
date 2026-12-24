from typing import override

from framework.starter_ai.core.middleware.ai_middleware import AiMiddleware
from framework.starter_ai.decorators.ai_middleware import ai_middleware
from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes
from framework.starter_ai.exception.ai_exception import AiException
from framework.starter_ai.model.step import Step


@ai_middleware(order=10)
class ContextLimitMiddleware(AiMiddleware):
    @override
    async def before_model(self, step: Step) -> None:
        if step.input_bytes > step.limits.max_input_bytes:
            raise AiException(AiErrorCodes.CONTEXT_TOO_LARGE)

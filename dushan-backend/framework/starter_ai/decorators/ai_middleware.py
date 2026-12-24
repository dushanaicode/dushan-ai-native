from collections.abc import Callable

from framework.starter_ai.core.middleware.ai_middleware import AiMiddleware
from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes
from framework.starter_ai.exception.ai_exception import AiException
from framework.starter_di.decorators.components import framework
from framework.starter_di.decorators.di_component_metadata import DiComponentMetadata
from framework.starter_di.definitions.enums.component_scope_enum import ComponentScopeEnum


def ai_middleware(*, order: int) -> Callable[[type[AiMiddleware]], type[AiMiddleware]]:
    """声明中间件顺序，实例的创建与收集交给 DI。"""

    def decorate(cls: type[AiMiddleware]) -> type[AiMiddleware]:
        if (
            not issubclass(cls, AiMiddleware)
            or DiComponentMetadata.ATTRIBUTE in cls.__dict__
            or "order" in cls.__dict__
            or type(order) is not int
        ):
            raise AiException(AiErrorCodes.REGISTRATION_CONFLICT)
        cls.order = order
        return framework(providers=(AiMiddleware,), scope=ComponentScopeEnum.SINGLETON)(cls)

    return decorate

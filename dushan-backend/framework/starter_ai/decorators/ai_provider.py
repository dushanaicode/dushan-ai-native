import re
from collections.abc import Callable

from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes
from framework.starter_ai.exception.ai_exception import AiException
from framework.starter_ai.provider.base_provider import BaseProvider
from framework.starter_di.decorators.components import framework
from framework.starter_di.decorators.di_component_metadata import DiComponentMetadata
from framework.starter_di.definitions.enums.component_scope_enum import ComponentScopeEnum


def ai_provider(code: str) -> Callable[[type[BaseProvider]], type[BaseProvider]]:
    """声明协议码，实例的创建与收集交给 DI。"""

    def decorate(cls: type[BaseProvider]) -> type[BaseProvider]:
        if (
            not issubclass(cls, BaseProvider)
            or DiComponentMetadata.ATTRIBUTE in cls.__dict__
            or "protocol" in cls.__dict__
            or not isinstance(code, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", code)
        ):
            raise AiException(AiErrorCodes.REGISTRATION_CONFLICT)
        cls.protocol = code
        return framework(providers=(BaseProvider,), scope=ComponentScopeEnum.SINGLETON)(cls)

    return decorate

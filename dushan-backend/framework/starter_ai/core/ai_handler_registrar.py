from types import MappingProxyType

from framework.starter_ai.core.middleware.ai_middleware import AiMiddleware
from framework.starter_ai.core.middleware.ai_middleware_chain import AiMiddlewareChain
from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes
from framework.starter_ai.exception.ai_exception import AiException
from framework.starter_ai.provider.base_provider import BaseProvider
from framework.starter_di.decorators.components import framework
from framework.starter_di.definitions.enums.component_scope_enum import ComponentScopeEnum


@framework(scope=ComponentScopeEnum.SINGLETON)
class AiHandlerRegistrar:
    """按应用冻结 DI 发现的协议和中间件，不保存请求状态。"""

    def __init__(self, providers: list[BaseProvider], middlewares: list[AiMiddleware]) -> None:
        by_code = {provider.protocol: provider for provider in providers}
        if len(by_code) != len(providers) or len({item.order for item in middlewares}) != len(
            middlewares
        ):
            raise AiException(AiErrorCodes.REGISTRATION_CONFLICT)
        if "chat_completions" not in by_code:
            raise AiException(AiErrorCodes.PROTOCOL_UNAVAILABLE)
        self.providers = MappingProxyType(by_code)
        self.chain = AiMiddlewareChain(tuple(sorted(middlewares, key=lambda item: item.order)))

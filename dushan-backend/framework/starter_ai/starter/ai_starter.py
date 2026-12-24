from framework.common.dates.date_utils import DateUtils
from framework.starter_ai.config.ai_settings import AiSettings
from framework.starter_ai.core.ai_handler_registrar import AiHandlerRegistrar
from framework.starter_ai.core.ai_runtime import AiRuntime
from framework.starter_ai.core.engine.tool_calling_engine import ToolCallingEngine
from framework.starter_ai.core.model_client import ModelClient
from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes
from framework.starter_ai.exception.ai_exception import AiException
from framework.starter_ai.spi.ai_approval_provider import AiApprovalProvider
from framework.starter_ai.spi.ai_model_source import AiModelSource
from framework.starter_ai.spi.ai_tool_source import AiToolSource
from framework.starter_ai.spi.ai_usage_hook import AiUsageHook
from framework.starter_di.core.di_container import DiContainer
from framework.starter_di.decorators.components import starter
from framework.starter_di.definitions.enums.component_scope_enum import ComponentScopeEnum
from framework.starter_i18n.public import I18nTranslator


@starter(scope=ComponentScopeEnum.SINGLETON)
class AiStarter:
    def __init__(
        self,
        settings: AiSettings,
        container: DiContainer,
        handlers: AiHandlerRegistrar,
        client: ModelClient,
    ) -> None:
        self._enabled = settings.enabled
        self._container = container
        self._handlers = handlers
        self._client = client
        self._runtime: AiRuntime | None = None

    async def open(self) -> AiRuntime:
        if not self._enabled or self._runtime is not None:
            raise AiException(AiErrorCodes.ENGINE_UNAVAILABLE)
        # 禁用应用不依赖任何业务适配器，启用时四个 SPI 必须全部解析成功。
        engine = ToolCallingEngine(
            self._handlers,
            self._container.get(AiModelSource),
            self._container.get(AiToolSource),
            self._container.get(AiApprovalProvider),
            self._container.get(AiUsageHook),
            self._container.get(DateUtils),
            self._container.get(I18nTranslator),
        )
        protocols = {code: code for code in self._handlers.providers}
        protocols["chat_completions"] = "OpenAI Chat Completions"
        await self._client.open()
        self._runtime = AiRuntime(engine, self._client, protocols)
        return self._runtime

    async def close(self) -> None:
        if self._runtime is not None:
            await self._runtime.close()
            self._runtime = None

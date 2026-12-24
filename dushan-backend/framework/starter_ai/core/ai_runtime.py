from collections.abc import Mapping
from types import MappingProxyType

from framework.starter_ai.core.engine.tool_calling_engine import ToolCallingEngine
from framework.starter_ai.core.model_client import ModelClient
from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes
from framework.starter_ai.exception.ai_exception import AiException


class AiRuntime:
    """只在所属应用打开期间接受新请求。"""

    def __init__(
        self, engine: ToolCallingEngine, client: ModelClient, protocols: Mapping[str, str]
    ) -> None:
        self._engine: ToolCallingEngine | None = engine
        self._client = client
        self._protocols = MappingProxyType(dict(protocols))

    @property
    def engine(self) -> ToolCallingEngine:
        if self._engine is None:
            raise AiException(AiErrorCodes.ENGINE_UNAVAILABLE)
        return self._engine

    @property
    def is_ready(self) -> bool:
        return self._engine is not None

    @property
    def protocols(self) -> Mapping[str, str]:
        return self._protocols

    async def validate_base_url(self, base_url: str) -> str:
        if not self.is_ready:
            raise AiException(AiErrorCodes.ENGINE_UNAVAILABLE)
        return await self._client.validate_base_url(base_url)

    async def close(self) -> None:
        self._engine = None
        await self._client.close()

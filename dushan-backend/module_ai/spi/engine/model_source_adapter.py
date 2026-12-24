from contextlib import AbstractAsyncContextManager
from typing import override

from framework.starter_ai.public import AiModelSource, Limits, ModelTarget, Turn
from framework.starter_di.public import Inject, service
from module_ai.service.model.model_service import ModelService


@service(interface=AiModelSource)
class ModelSourceAdapter(AiModelSource):
    model_service: ModelService = Inject()

    @override
    async def load_limits(self) -> Limits:
        return await self.model_service.load_limits()

    @override
    def open_model(self, turn: Turn) -> AbstractAsyncContextManager[ModelTarget]:
        return self.model_service.open_model(turn)

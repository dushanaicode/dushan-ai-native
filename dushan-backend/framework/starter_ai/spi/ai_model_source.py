from contextlib import AbstractAsyncContextManager
from typing import Protocol, runtime_checkable

from framework.starter_ai.model.limits import Limits
from framework.starter_ai.model.model_target import ModelTarget
from framework.starter_ai.model.turn import Turn


@runtime_checkable
class AiModelSource(Protocol):
    async def load_limits(self) -> Limits: ...
    def open_model(self, turn: Turn) -> AbstractAsyncContextManager[ModelTarget]: ...

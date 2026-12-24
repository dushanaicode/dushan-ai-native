from typing import Protocol, runtime_checkable

from framework.starter_ai.model.turn import Turn
from framework.starter_ai.model.usage import Usage


@runtime_checkable
class AiUsageHook(Protocol):
    async def started(self, turn: Turn, step: int) -> None: ...
    async def finished(self, turn: Turn, step: int, usage: Usage) -> None: ...

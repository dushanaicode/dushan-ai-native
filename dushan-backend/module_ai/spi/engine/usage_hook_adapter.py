from typing import override

from framework.starter_ai.public import AiUsageHook, Turn, Usage
from framework.starter_di.public import Inject, service
from module_ai.service.usage.usage_service import UsageService


@service(interface=AiUsageHook)
class UsageHookAdapter(AiUsageHook):
    usage_service: UsageService = Inject()

    @override
    async def started(self, turn: Turn, step: int) -> None:
        await self.usage_service.started(turn, step)

    @override
    async def finished(self, turn: Turn, step: int, usage: Usage) -> None:
        await self.usage_service.finished(turn, step, usage)

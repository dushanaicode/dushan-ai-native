from typing import override

from framework.starter_ai.public import (
    AiToolSource,
    Limits,
    ModuleCount,
    PreparedCall,
    SearchResult,
    ToolCall,
    ToolResult,
    ToolSpec,
)
from framework.starter_di.public import Inject, service
from module_ai.service.tool.tool_service import ToolService


@service(interface=AiToolSource)
class ToolSourceAdapter(AiToolSource):
    tools: ToolService = Inject()

    @override
    async def module_counts(self) -> tuple[ModuleCount, ...]:
        return await self.tools.module_counts()

    @override
    async def search(self, query: str, turn_limits: Limits) -> SearchResult:
        return await self.tools.search(query, turn_limits)

    @override
    async def prepare(self, spec: ToolSpec, call: ToolCall) -> PreparedCall:
        return await self.tools.prepare(spec, call)

    @override
    async def execute_read(self, call: PreparedCall) -> ToolResult:
        return await self.tools.execute_read(call)

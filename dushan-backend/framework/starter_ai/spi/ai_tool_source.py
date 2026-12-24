from typing import Protocol, runtime_checkable

from framework.starter_ai.model.limits import Limits
from framework.starter_ai.model.module_count import ModuleCount
from framework.starter_ai.model.prepared_call import PreparedCall
from framework.starter_ai.model.search_result import SearchResult
from framework.starter_ai.model.tool_call import ToolCall
from framework.starter_ai.model.tool_result import ToolResult
from framework.starter_ai.model.tool_spec import ToolSpec


@runtime_checkable
class AiToolSource(Protocol):
    async def module_counts(self) -> tuple[ModuleCount, ...]: ...
    async def search(self, query: str, turn_limits: Limits) -> SearchResult: ...
    async def prepare(self, spec: ToolSpec, call: ToolCall) -> PreparedCall: ...
    async def execute_read(self, call: PreparedCall) -> ToolResult: ...

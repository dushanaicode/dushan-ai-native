from pydantic import Field

from framework.starter_ai.model.contract_dto import ContractDTO, Count
from framework.starter_ai.model.module_count import ModuleCount
from framework.starter_ai.model.tool_spec import ToolSpec


class SearchResult(ContractDTO):
    modules: tuple[ModuleCount, ...]
    specs: tuple[ToolSpec, ...]
    more: tuple[str, ...] = Field(max_length=20)
    total: Count

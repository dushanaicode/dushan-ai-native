from typing import Literal

from pydantic import Field

from framework.starter_ai.model.contract_dto import ContractDTO
from framework.starter_ai.model.tool_call import ToolCall


class ModelMessage(ContractDTO):
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = Field(repr=False)
    call: ToolCall | None = Field(repr=False)
    tool_call_id: str | None

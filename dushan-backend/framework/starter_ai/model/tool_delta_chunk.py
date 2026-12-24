from typing import Literal

from pydantic import Field

from framework.starter_ai.model.contract_dto import ContractDTO


class ToolDeltaChunk(ContractDTO):
    kind: Literal["tool_delta"]
    index: Literal[0]
    call_id: str | None
    name: str | None
    arguments_delta: str | None = Field(repr=False)

from pydantic import Field, JsonValue

from framework.starter_ai.model.contract_dto import ContractDTO


class ToolCall(ContractDTO):
    call_id: str
    name: str
    arguments: dict[str, JsonValue] = Field(repr=False)

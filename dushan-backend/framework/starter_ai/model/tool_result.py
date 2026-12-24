from pydantic import Field, JsonValue

from framework.starter_ai.model.contract_dto import ContractDTO, Count, RequestId


class ToolResult(ContractDTO):
    data: JsonValue = Field(repr=False)
    omitted: tuple[str, ...]
    truncated: bool
    returned: Count
    target_request_id: RequestId = Field(exclude=True)

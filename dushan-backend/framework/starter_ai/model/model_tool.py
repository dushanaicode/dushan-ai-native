from pydantic import JsonValue

from framework.starter_ai.model.contract_dto import ContractDTO


class ModelTool(ContractDTO):
    name: str
    description: str
    input_schema: dict[str, JsonValue]

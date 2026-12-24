from pydantic import Field, JsonValue

from framework.starter_ai.model.contract_dto import ContractDTO


class ReadRecord(ContractDTO):
    route_key: str
    parameters: tuple[str, ...]
    omitted: tuple[str, ...]
    data: JsonValue = Field(repr=False)

from typing import Literal

from pydantic import JsonValue

from framework.starter_ai.model.contract_dto import ContractDTO, Digest

type Effect = Literal["read", "write"]


class ToolSpec(ContractDTO):
    route_key: str
    definition_hash: Digest
    effect: Effect
    summary: str
    input_schema: dict[str, JsonValue]

from pydantic import Field, JsonValue

from framework.starter_ai.model.contract_dto import ContractDTO, Digest


class NormalizedCall(ContractDTO):
    """规范化命令。仅此对象按别名序列化后计算 argument_hash。"""

    route_key: str = Field(serialization_alias="routeKey")
    definition_hash: Digest = Field(serialization_alias="definitionHash")
    path: dict[str, JsonValue] = Field(repr=False)
    query: dict[str, JsonValue] = Field(repr=False)
    body: dict[str, JsonValue] | None = Field(repr=False)

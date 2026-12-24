from pydantic import Field

from framework.starter_ai.model.contract_dto import ContractDTO


class ActionTarget(ContractDTO):
    label: str
    id: str = Field(repr=False)
    name: str | None = Field(repr=False)

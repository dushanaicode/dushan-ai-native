from pydantic import Field

from framework.starter_ai.model.contract_dto import ContractDTO


class ModuleCount(ContractDTO):
    module: str
    name: str
    count: int = Field(gt=0)

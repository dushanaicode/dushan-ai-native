from pydantic import Field

from framework.starter_ai.model.contract_dto import ContractDTO


class Delta(ContractDTO):
    text: str = Field(min_length=1, repr=False)

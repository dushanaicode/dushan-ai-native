from typing import Literal

from pydantic import Field

from framework.starter_ai.model.contract_dto import ContractDTO


class Error(ContractDTO):
    code: int = Field(gt=0)
    state: Literal["failed", "unknown"]

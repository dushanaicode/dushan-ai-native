from typing import Literal

from framework.starter_ai.model.contract_dto import ContractDTO


class Done(ContractDTO):
    state: Literal["completed"]

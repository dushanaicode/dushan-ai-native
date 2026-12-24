from typing import Literal

from framework.starter_ai.model.contract_dto import ContractDTO, Digest, Id

type Choice = Literal["approve", "reject"]


class Decision(ContractDTO):
    id: Id
    argument_hash: Digest
    decision: Choice

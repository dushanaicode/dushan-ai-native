from pydantic import Field

from framework.starter_ai.model.contract_dto import ContractDTO, Count
from framework.starter_ai.model.limits import Limits


class Step(ContractDTO):
    index: int = Field(ge=1)
    tool_count: Count
    input_bytes: Count
    limits: Limits

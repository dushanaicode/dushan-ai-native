from framework.starter_ai.model.contract_dto import ContractDTO
from framework.starter_ai.model.tool_spec import Effect


class Match(ContractDTO):
    route_key: str
    summary: str
    effect: Effect

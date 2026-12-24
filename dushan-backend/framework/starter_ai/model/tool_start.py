from framework.starter_ai.model.contract_dto import ContractDTO


class ToolStart(ContractDTO):
    call_id: str
    route_key: str

from framework.starter_ai.model.contract_dto import ContractDTO


class ToolEnd(ContractDTO):
    call_id: str
    truncated: bool

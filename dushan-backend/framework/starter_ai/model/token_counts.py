from framework.starter_ai.model.contract_dto import ContractDTO, Count


class TokenCounts(ContractDTO):
    input_tokens: Count
    output_tokens: Count

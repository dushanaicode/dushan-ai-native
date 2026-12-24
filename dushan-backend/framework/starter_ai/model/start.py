from framework.starter_ai.model.contract_dto import ContractDTO, Id


class Start(ContractDTO):
    conversation_id: Id
    message_id: Id

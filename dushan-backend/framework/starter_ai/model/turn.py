from pydantic import Field

from framework.starter_ai.model.contract_dto import ContractDTO, Id, RequestId
from framework.starter_ai.model.history_message import HistoryMessage
from framework.starter_ai.model.limits import Limits


class Turn(ContractDTO):
    conversation_id: Id
    request_id: RequestId
    message_id: Id
    model_id: Id
    provider_id: Id
    text: str = Field(min_length=1, max_length=4000, repr=False)
    history: tuple[HistoryMessage, ...] = Field(repr=False)
    limits: Limits

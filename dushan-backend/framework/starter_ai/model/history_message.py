from typing import Literal

from pydantic import Field

from framework.starter_ai.model.contract_dto import ContractDTO


class HistoryMessage(ContractDTO):
    role: Literal["user", "assistant"]
    text: str = Field(repr=False)

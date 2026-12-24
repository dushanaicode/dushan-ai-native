from typing import Literal

from pydantic import Field

from framework.starter_ai.model.contract_dto import ContractDTO


class TextChunk(ContractDTO):
    kind: Literal["text"]
    text: str = Field(repr=False)

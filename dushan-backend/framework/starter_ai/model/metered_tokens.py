from typing import Literal, Self

from pydantic import model_validator

from framework.starter_ai.model.contract_dto import ContractDTO, Count

type Meter = Literal["actual", "estimated", "unknown"]


class MeteredTokens(ContractDTO):
    meter: Meter
    input_tokens: Count | None
    output_tokens: Count | None

    @model_validator(mode="after")
    def check_meter(self) -> Self:
        unknown = self.meter == "unknown"
        if (self.input_tokens is None) != unknown or (self.output_tokens is None) != unknown:
            raise ValueError("仅未知用量的两个计数均为空")
        return self

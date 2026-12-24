from pydantic import Field

from framework.starter_ai.model.action_target import ActionTarget
from framework.starter_ai.model.contract_dto import ContractDTO


class PreviewField(ContractDTO):
    field: str
    technical: bool
    unchanged: bool
    references: tuple[ActionTarget, ...] = Field(repr=False)
    label: str
    value: str = Field(repr=False)
    value_text: str | None = Field(repr=False, serialization_alias="valueText")
    current_text: str | None = Field(repr=False, serialization_alias="currentText")

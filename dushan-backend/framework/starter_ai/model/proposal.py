from datetime import datetime

from pydantic import Field

from framework.starter_ai.model.action_target import ActionTarget
from framework.starter_ai.model.contract_dto import ContractDTO, Count, Digest, Id
from framework.starter_ai.model.preview_field import PreviewField


class Proposal(ContractDTO):
    id: Id
    route_key: str
    summary: str
    caution: str | None
    argument_hash: Digest
    definition_hash: Digest
    targets: tuple[ActionTarget, ...] = Field(repr=False)
    target_count: Count
    preview: tuple[PreviewField, ...] = Field(repr=False)
    expires_at: datetime

from pydantic import Field

from framework.starter_ai.model.contract_dto import ContractDTO, Digest
from framework.starter_ai.model.normalized_call import NormalizedCall
from framework.starter_ai.model.preview_snapshot import PreviewSnapshot
from framework.starter_ai.model.tool_spec import ToolSpec


class PreparedCall(ContractDTO):
    spec: ToolSpec
    normalized: NormalizedCall = Field(repr=False)
    argument_hash: Digest
    policy_version: int = Field(ge=1)
    snapshot: PreviewSnapshot = Field(repr=False)

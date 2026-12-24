from typing import Literal

from framework.common.schemas.request import IdReqVO
from framework.starter_ai.public import Digest


class ApproveReqVO(IdReqVO):
    argument_hash: Digest
    decision: Literal["approve"]

from typing import Literal

from framework.common.schemas.request import IdReqVO
from framework.starter_ai.public import Digest


class RejectReqVO(IdReqVO):
    argument_hash: Digest
    decision: Literal["reject"]

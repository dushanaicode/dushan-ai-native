from pydantic import Field

from framework.common.schemas import BaseRequestVO
from framework.starter_ai.public import Digest


class GrantReqVO(BaseRequestVO):
    route_key: str
    definition_hash: Digest
    result_fields: list[str] = Field(min_length=1)

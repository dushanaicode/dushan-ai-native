from pydantic import Field

from framework.common.schemas import BaseRequestVO
from framework.starter_ai.public import Digest
from module_ai.controller.admin.tool.vo.grant_req_vo import GrantReqVO


class PolicyUpdateReqVO(BaseRequestVO):
    version: int = Field(strict=True, ge=1, le=2147483647)
    catalog_hash: Digest
    grants: list[GrantReqVO]
    acknowledged: list[str]

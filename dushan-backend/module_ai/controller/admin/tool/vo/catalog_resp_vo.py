from framework.common.schemas import BaseVO
from framework.starter_ai.public import Digest, Mode
from module_ai.controller.admin.tool.vo.grant_req_vo import GrantReqVO
from module_ai.controller.admin.tool.vo.route_resp_vo import RouteRespVO


class CatalogRespVO(BaseVO):
    version: int
    catalog_hash: Digest
    mode: Mode
    routes: tuple[RouteRespVO, ...]
    grants: list[GrantReqVO]

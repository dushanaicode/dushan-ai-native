from pydantic import Field

from module_product.controller.admin.vo.version_req_vo import VersionReqVO
from module_product.controller.product_fields import Switch


class SpuStatusReqVO(VersionReqVO):
    status: Switch = Field(description="状态，参见 ProductStatusEnum")

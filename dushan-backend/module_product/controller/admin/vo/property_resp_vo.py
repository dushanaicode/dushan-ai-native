from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_product.controller.admin.vo.property_value_resp_vo import PropertyValueRespVO


class PropertyRespVO(BaseVO):
    id: SnowflakeIdStr
    name: str
    version: int
    values: list[PropertyValueRespVO]

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO


class SpecReqVO(BaseRequestVO):
    property_id: SnowflakeIdInput
    value_id: SnowflakeIdInput

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO


class PayIdReqVO(BaseRequestVO, validate_by_name=False):
    id: SnowflakeIdInput

from pydantic import Field

from framework.common.schemas import BaseRequestVO


class GatewayRequest(BaseRequestVO, strict=True, validate_by_name=False, hide_input_in_errors=True):
    v: int = Field(ge=1, le=1)

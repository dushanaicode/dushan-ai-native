from typing import Literal

from pydantic import Field

from module_im.controller.internal.gateway_request import GatewayRequest


class ConsumeRequest(GatewayRequest):
    ticket: str = Field(pattern=r"^[A-Za-z0-9_-]{16,512}$", repr=False)
    audience: Literal["im", "im-service", "im-member"]
    origin: str

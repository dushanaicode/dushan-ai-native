from typing import Literal

from pydantic import Field

from module_im.controller.internal.gateway_request import GatewayRequest


class ReferenceRequest(GatewayRequest):
    client_id: str = Field(alias="clientId", pattern=r"^[0-9a-f]{32}$")
    ref: str = Field(pattern=r"^[A-Za-z0-9_-]{64}$", repr=False)
    audience: Literal["im", "im-service", "im-member"]

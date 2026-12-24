from typing import Literal

from module_im.controller.internal.gateway_request import GatewayRequest


class ReadyRequest(GatewayRequest):
    op: Literal["ready"]

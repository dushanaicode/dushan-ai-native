from typing import Literal

from framework.common.schemas import BaseRequestVO


class WebSocketTicketReqVO(BaseRequestVO):
    audience: Literal["system", "infra", "im", "im-service"]

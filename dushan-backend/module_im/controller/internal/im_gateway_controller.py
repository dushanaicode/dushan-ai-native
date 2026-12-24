import hmac
from ipaddress import ip_address, ip_network
from typing import Annotated

from fastapi import HTTPException, Request, Response
from pydantic import Field, TypeAdapter

from framework.common.utils import JsonUtils
from framework.starter_di.public import Inject, conditional
from framework.starter_security.public import SecurityErrorCodes, SecurityException
from framework.starter_web.public import AccessLogPolicy, ResponseHeaders, Result, RoutePolicy
from framework.starter_web.routing.decorators import controller, route
from framework.starter_websocket.public import WebSocketConstants
from module_im.config.im_settings import ImSettings
from module_im.controller.internal.consume_request import ConsumeRequest
from module_im.controller.internal.delivery_request import DeliveryRequest
from module_im.controller.internal.ready_request import ReadyRequest
from module_im.controller.internal.session_request import SessionRequest
from module_im.service.realtime.im_gateway_service import ImGatewayService

CHECK_REQUEST = TypeAdapter(
    Annotated[ReadyRequest | SessionRequest | DeliveryRequest, Field(discriminator="op")]
)


@conditional(lambda config: config.get_config(ImSettings).ws_mode == "gateway")
@controller("/internal/im/ws", policy=RoutePolicy.public())
class ImGatewayController:
    """内网监听由代理验证双向 TLS。此处只验证实际对端和独立服务凭据。"""

    _PRIVATE_NETWORKS = tuple(
        ip_network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
    )

    settings: ImSettings = Inject()
    gateway: ImGatewayService = Inject()

    async def _body(self, request: Request, response: Response):
        headers = request.headers
        tokens = headers.getlist("x-im-gateway-token")
        if request.client is None:
            raise SecurityException(SecurityErrorCodes.DENIED)
        try:
            peer = ip_address(request.client.host)
        except ValueError:
            raise SecurityException(SecurityErrorCodes.DENIED) from None
        if (
            not (peer.is_loopback or any(peer in network for network in self._PRIVATE_NETWORKS))
            or len(tokens) != 1
            or not hmac.compare_digest(
                tokens[0].encode("latin-1"), self.settings.gateway_token.get_secret_value().encode()
            )
            or any(
                (key != "x-im-gateway-token" and WebSocketConstants.credential_header(key))
                or key.replace("-", "").replace("_", "")
                in {
                    "cookie",
                    "origin",
                    "forwarded",
                    "xforwardedfor",
                    "xrealip",
                }
                for key in headers
            )
        ):
            raise SecurityException(SecurityErrorCodes.DENIED)
        if request.scope["query_string"] or headers.getlist("content-type") != ["application/json"]:
            raise HTTPException(400)
        response.headers.update(ResponseHeaders.with_no_store())
        try:
            return JsonUtils.loads((await request.body()).decode("utf-8"))
        except (ValueError, RecursionError):
            raise HTTPException(400) from None

    @route("/consume", methods=("POST",), include_in_schema=False)
    @AccessLogPolicy(enabled=False)
    async def consume(self, request: Request, response: Response) -> Result[dict]:
        data = await self._body(request, response)
        try:
            body = ConsumeRequest.model_validate(data)
        except ValueError:
            raise HTTPException(422) from None
        return Result.success(await self.gateway.consume(body))

    @route("/check", methods=("POST",), include_in_schema=False)
    @AccessLogPolicy(enabled=False)
    async def check(self, request: Request, response: Response) -> Result[dict]:
        data = await self._body(request, response)
        try:
            body = CHECK_REQUEST.validate_python(data)
        except ValueError:
            raise HTTPException(422) from None
        return Result.success(await self.gateway.check(body))

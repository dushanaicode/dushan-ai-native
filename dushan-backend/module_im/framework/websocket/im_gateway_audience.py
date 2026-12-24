from dataclasses import replace

from framework.starter_di.public import conditional
from framework.starter_websocket.public import socket_audience
from module_im.config.im_settings import ImSettings
from module_im.framework.websocket.im_service_socket import MEMBER_AUDIENCE, SERVICE_AUDIENCE
from module_im.framework.websocket.im_socket_audience import IM_AUDIENCE


@conditional(lambda config: config.get_config(ImSettings).ws_mode == "gateway")
@socket_audience(replace(IM_AUDIENCE, external=True))
class ImGatewayAudience:
    """只向网关提供员工策略，禁止 Python 旁路。"""


@conditional(lambda config: config.get_config(ImSettings).ws_mode == "gateway")
@socket_audience(replace(SERVICE_AUDIENCE, external=True))
class ImGatewayServiceAudience:
    """沿用原受众策略，握手只经网关。"""


@conditional(lambda config: config.get_config(ImSettings).ws_mode == "gateway")
@socket_audience(replace(MEMBER_AUDIENCE, external=True))
class ImGatewayMemberAudience:
    """沿用原受众策略，握手只经网关。"""

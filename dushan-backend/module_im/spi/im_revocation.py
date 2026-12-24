from framework.starter_cache.public import CacheException
from framework.starter_di.public import Inject, service
from framework.starter_security.public import SecurityException, SecurityService
from framework.starter_websocket.public import (
    WebSocketConstants,
    WebSocketException,
    WebSocketService,
)
from module_im.config.im_settings import ImSettings
from module_im.framework.websocket.im_gateway_publisher import ImGatewayPublisher
from module_im.framework.websocket.im_realtime_projection import delivery_counts
from module_system.spi.auth.socket_revocation_provider import SocketRevocationProvider


@service(interface=SocketRevocationProvider)
class ImRevocation(SocketRevocationProvider):
    settings: ImSettings = Inject()
    security: SecurityService = Inject()
    websocket: WebSocketService = Inject()
    gateway: ImGatewayPublisher = Inject()

    async def invalidate(self, family_id: str) -> None:
        try:
            if self.settings.ws_mode == "gateway":
                await self.gateway.publish(
                    "invalidate", familyTag=self.gateway.family_tag(family_id)
                )
            else:
                await self.security.run_workload(
                    "module_im",
                    self.websocket.invalidate,
                    capability=WebSocketConstants.INVALIDATE_CAPABILITY,
                    family_id=family_id,
                )
            delivery_counts[f"invalidate_{self.settings.ws_mode}"] += 1
        except (CacheException, WebSocketException, SecurityException, TimeoutError):
            # 撤销已经提交。通知丢失时逐帧及周期复验仍以主库为准。
            delivery_counts["invalidate_failed"] += 1

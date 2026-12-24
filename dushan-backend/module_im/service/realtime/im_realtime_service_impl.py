from framework.common.exception import ServiceException
from framework.starter_cache.public import CacheException
from framework.starter_data_permission.public import DataPermissionException
from framework.starter_database.public import DatabaseException
from framework.starter_di.public import Inject, service
from framework.starter_security.public import LoginSession, SecurityException, SecurityService
from framework.starter_websocket.public import (
    SocketMessage,
    SocketTarget,
    SocketTargetKind,
    WebSocketErrorCodes,
    WebSocketException,
    WebSocketService,
)
from module_im.config.im_settings import ImSettings
from module_im.framework.websocket.im_gateway_publisher import ImGatewayPublisher
from module_im.framework.websocket.im_realtime_payload import ImRealtimePayload
from module_im.framework.websocket.im_realtime_projection import delivery_counts
from module_im.framework.websocket.im_socket_audience import IM_POLICY
from module_im.service.conversation.im_conversation_access_service import (
    ImConversationAccessService,
)
from module_im.service.realtime.im_realtime_service import ImRealtimeService


@service(interface=ImRealtimeService)
class ImRealtimeServiceImpl(ImRealtimeService):
    settings: ImSettings = Inject()
    gateway: ImGatewayPublisher = Inject()
    websocket: WebSocketService = Inject()
    security: SecurityService = Inject()
    access: ImConversationAccessService = Inject()

    async def notify_committed(
        self, *, sender: LoginSession, conversation_id: int, seq: int
    ) -> None:
        async def deliver(identity: LoginSession) -> None:
            targets = await self.access.delivery_targets(conversation_id=conversation_id, seq=seq)
            if targets is None or targets[0] != int(identity.account_id):
                delivery_counts["sender_denied"] += 1
                return
            payload = ImRealtimePayload(conversation_id=conversation_id, seq=seq).to_response()
            for account in targets:
                try:
                    if self.settings.ws_mode == "gateway":
                        delivery_counts["gateway"] += 1
                        subscribers = await self.gateway.publish(
                            "deliver",
                            target={"domain": "admin", "accountId": str(account), "audience": "im"},
                            **payload,
                        )
                        if subscribers == 0:
                            delivery_counts["no_subscriber"] += 1
                    else:
                        delivery_counts["direct"] += 1
                        target = SocketTarget(
                            kind=SocketTargetKind.MEMBER, audience="im", member_id=str(account)
                        )
                        receipt = await self.websocket.send(
                            target, SocketMessage(type="im-message", payload=payload)
                        )
                        delivery_counts["accepted"] += receipt.accepted
                except TimeoutError:
                    delivery_counts["timeout"] += 1
                except WebSocketException as error:
                    reason = (
                        "closed"
                        if error.error_code is WebSocketErrorCodes.CLOSED
                        else "send_failed"
                    )
                    delivery_counts[reason] += 1
                except SecurityException:
                    delivery_counts["send_denied"] += 1
                except (
                    CacheException,
                    DatabaseException,
                    DataPermissionException,
                    ServiceException,
                ):
                    delivery_counts["send_query_failed"] += 1

        try:
            await self.security.run_session_reference(sender, IM_POLICY, deliver)
        except SecurityException:
            delivery_counts["sender_auth_failed"] += 1
        except (DatabaseException, DataPermissionException, ServiceException):
            delivery_counts["sender_query_failed"] += 1
        except TimeoutError:
            delivery_counts["timeout"] += 1

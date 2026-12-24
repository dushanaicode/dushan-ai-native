from collections import Counter

from framework.common.exception import ServiceException
from framework.starter_data_permission.public import DataPermissionException
from framework.starter_database.public import DatabaseException
from framework.starter_di.public import Inject, service
from framework.starter_security.public import SecurityContext, SecurityException
from module_im.framework.websocket.im_realtime_payload import ImRealtimePayload
from module_im.service.conversation.im_conversation_access_service import (
    ImConversationAccessService,
)

delivery_counts: Counter[str] = Counter()


@service
class ImRealtimeProjection:
    access: ImConversationAccessService = Inject()
    security: SecurityContext = Inject()

    async def sender_for_recipient(self, conversation_id: int, seq: int) -> str | None:
        targets = await self.access.delivery_targets(conversation_id=conversation_id, seq=seq)
        if targets is None or int(self.security.require().account_id) not in targets:
            return None
        return str(targets[0])

    async def project(self, payload: ImRealtimePayload, context) -> ImRealtimePayload | None:
        try:
            if (
                await self.sender_for_recipient(int(payload.conversation_id), int(payload.seq))
                is not None
            ):
                return payload
        except (DatabaseException, DataPermissionException, ServiceException):
            delivery_counts["projection_query_failed"] += 1
            return None
        except SecurityException:
            delivery_counts["projection_auth_failed"] += 1
            return None
        delivery_counts["projection_denied"] += 1
        return None

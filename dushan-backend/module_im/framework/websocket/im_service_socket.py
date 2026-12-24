from framework.common.exception import ServiceException
from framework.common.schemas import BaseVO
from framework.starter_data_permission.public import DataPermissionException
from framework.starter_database.public import DatabaseException, SessionProvider
from framework.starter_di.public import Inject, conditional, service
from framework.starter_security.public import SecurityException, SecurityRealm
from framework.starter_web.public import RoutePolicy
from framework.starter_websocket.public import (
    AudienceDefinition,
    EventDefinition,
    socket_audience,
    socket_event,
)
from module_im.config.im_settings import ImSettings
from module_im.dal.mapper.im_service_event_mapper import ImServiceEventMapper
from module_im.definitions.constants.im_constants import ImConstants
from module_im.framework.websocket.im_realtime_payload import ImRealtimePayload
from module_im.framework.websocket.im_realtime_projection import delivery_counts
from module_im.service.desk.access import ServiceAccess


class RefreshPayload(BaseVO):
    """只提示重新核对权限与归属。"""


@service
class ServiceProjection:
    access: ServiceAccess = Inject()
    database: SessionProvider = Inject()
    events: ImServiceEventMapper = Inject()

    async def project(self, payload: ImRealtimePayload | RefreshPayload, context):
        try:
            return await self.for_recipient(payload)
        except (ServiceException, SecurityException):
            delivery_counts["service_projection_denied"] += 1
            return None
        except (DatabaseException, DataPermissionException):
            delivery_counts["service_projection_failed"] += 1
            return None

    async def for_recipient(self, payload: ImRealtimePayload | RefreshPayload):
        revision = await self.access.caller_revision()
        async with self.database.transaction():
            identity = self.access.security.require()
            if isinstance(payload, RefreshPayload):
                if identity.domain == "member":
                    await self.access.member(self.access.account("member"))
                else:
                    await self.access.verify_revision(revision)
                return payload
            cid, seq = int(payload.conversation_id), int(payload.seq)
            row = await self.access.readable(cid, revision)
            if await self.events.exists_at(cid, seq):
                if identity.domain == "admin":
                    # 同一员工重新接手也不能接收旧段积压的水位。
                    event = await self.events.at_version(cid, row.version)
                    if seq < event.seq:
                        return None
                return payload
        return None


SERVICE_POLICY = RoutePolicy(
    domain="admin", realm=SecurityRealm.ACCOUNT, permissions=(ImConstants.SERVE,)
)


SERVICE_AUDIENCE = AudienceDefinition(
    key="im-service",
    policy=SERVICE_POLICY,
    send_policy=SERVICE_POLICY,
    workload_capability="im.service.notify",
    allow_global_targets=False,
    origins=None,
)


@conditional(lambda config: config.get_config(ImSettings).ws_mode == "direct")
@socket_audience(SERVICE_AUDIENCE)
class ImServiceAudience:
    """im-service 只允许同域单用户投递。"""


@socket_event(
    EventDefinition(
        audience="im-service",
        type="im-service-message",
        payload=ImRealtimePayload,
        policy=SERVICE_POLICY,
        projector=ServiceProjection,
    )
)
class ImServiceMessage:
    """im-service message"""


@socket_event(
    EventDefinition(
        audience="im-service",
        type="im-service-refresh",
        payload=RefreshPayload,
        policy=SERVICE_POLICY,
        projector=ServiceProjection,
    )
)
class ImServiceRefresh:
    """im-service refresh"""


MEMBER_POLICY = RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)


MEMBER_AUDIENCE = AudienceDefinition(
    key="im-member",
    policy=MEMBER_POLICY,
    send_policy=MEMBER_POLICY,
    workload_capability="im.service.notify",
    allow_global_targets=False,
    origins=("http://tauri.localhost", "tauri://localhost"),
)


@conditional(lambda config: config.get_config(ImSettings).ws_mode == "direct")
@socket_audience(MEMBER_AUDIENCE)
class ImMemberAudience:
    """im-member 只允许同域单用户投递。"""


@socket_event(
    EventDefinition(
        audience="im-member",
        type="im-service-message",
        payload=ImRealtimePayload,
        policy=MEMBER_POLICY,
        projector=ServiceProjection,
    )
)
class ImMemberMessage:
    """im-member message"""


@socket_event(
    EventDefinition(
        audience="im-member",
        type="im-service-refresh",
        payload=RefreshPayload,
        policy=MEMBER_POLICY,
        projector=ServiceProjection,
    )
)
class ImMemberRefresh:
    """im-member refresh"""

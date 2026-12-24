from functools import partial

from loguru import logger

from framework.common.exception import ServiceException
from framework.starter_cache.public import CacheException
from framework.starter_data_permission.public import DataPermissionException
from framework.starter_database.public import DatabaseException, SessionProvider
from framework.starter_di.public import Inject, service
from framework.starter_security.public import SecurityException, SecurityService
from framework.starter_websocket.public import (
    SocketMessage,
    SocketTarget,
    SocketTargetKind,
    WebSocketException,
    WebSocketService,
)
from module_im.config.im_settings import ImSettings
from module_im.dal.dataobject.im_service_session_do import ImServiceSessionDO
from module_im.dal.mapper.im_agent_state_mapper import ImAgentStateMapper
from module_im.dal.mapper.im_service_session_mapper import ImServiceSessionMapper
from module_im.framework.websocket.im_gateway_publisher import ImGatewayPublisher
from module_im.framework.websocket.im_realtime_payload import ImRealtimePayload
from module_im.framework.websocket.im_realtime_projection import delivery_counts
from module_im.service.desk.access import now
from module_member.api.user.member_user_api import MemberUserApi


@service
class ServiceNotifier:
    database: SessionProvider = Inject()
    security: SecurityService = Inject()
    settings: ImSettings = Inject()
    gateway: ImGatewayPublisher = Inject()
    websocket: WebSocketService = Inject()
    sessions: ImServiceSessionMapper = Inject()
    agents: ImAgentStateMapper = Inject()
    members: MemberUserApi = Inject()

    def register(
        self, row: ImServiceSessionDO, seq: int, *, refresh: bool, previous: int | None = None
    ) -> None:
        self.database.after_commit(
            partial(self.committed, row.conversation_id, row.version, seq, refresh, previous),
            required=True,
            name="im-service",
        )

    async def _current(
        self, cid: int, version: int, refresh: bool
    ) -> tuple[int, int | None, list[int]] | None:
        async with self.database.transaction():
            row = await self.sessions.find(ImServiceSessionDO.conversation_id == cid)
            if (
                row is None
                or row.version != version
                or not await self.members.eligible_service_ids([row.member_id])
            ):
                return None
            # 进线和重进时还没有接待者。只通知在岗工作台重读队列，不下发会话水位。
            waiting_agents = []
            if refresh and row.state == "waiting":
                at = now()
                waiting_agents = [
                    seat.agent_id for seat in await self.agents.online() if seat.lease_until > at
                ]
            return row.member_id, row.current_agent_id, waiting_agents

    async def _send(self, domain: str, account: int, msg: SocketMessage) -> None:
        target = SocketTarget(
            kind=SocketTargetKind.MEMBER,
            member_id=str(account),
            audience="im-service" if domain == "admin" else "im-member",
        )
        try:
            if self.settings.ws_mode == "gateway":
                action = "refresh" if msg.type == "im-service-refresh" else "deliver"
                subscribers = await self.gateway.publish(
                    action,
                    target={
                        "domain": domain,
                        "accountId": str(account),
                        "audience": target.audience,
                    },
                    **msg.payload,
                )
                delivery_counts["service_gateway"] += 1
                if subscribers == 0:
                    delivery_counts["no_subscriber"] += 1
                return
            receipt = await self.security.run_workload(
                "module_im",
                self.websocket.send,
                target,
                msg,
                domain=domain,
                capability="im.service.notify",
            )
            delivery_counts["service_accepted"] += receipt.accepted
        except (
            TimeoutError,
            CacheException,
            DatabaseException,
            DataPermissionException,
            ServiceException,
            SecurityException,
            WebSocketException,
        ):
            delivery_counts["service_send_failed"] += 1
            logger.warning("IM_SERVICE_SEND_FAILED")

    async def committed(
        self, cid: int, version: int, seq: int, refresh: bool, previous: int | None
    ) -> None:
        wake = SocketMessage(type="im-service-refresh", payload={})
        if previous is not None:
            await self._send("admin", previous, wake)
        try:
            current = await self.security.run_workload(
                "module_im", self._current, cid, version, refresh, capability="im.service.dispatch"
            )
        except (
            TimeoutError,
            DatabaseException,
            DataPermissionException,
            SecurityException,
            ServiceException,
        ):
            delivery_counts["service_check_failed"] += 1
            logger.warning("IM_SERVICE_CHECK_FAILED")
            return
        if current is None:
            return
        member, agent, waiting_agents = current
        message = SocketMessage(
            type="im-service-message",
            payload=ImRealtimePayload(conversation_id=cid, seq=seq).to_response(),
        )
        for domain, target in (("member", member), ("admin", agent)):
            if target is not None:
                if refresh:
                    await self._send(domain, target, wake)
                await self._send(domain, target, message)
        for account in waiting_agents:
            if account != previous:
                await self._send("admin", account, wake)

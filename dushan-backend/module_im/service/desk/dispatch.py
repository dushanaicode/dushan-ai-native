from datetime import datetime, timedelta

from loguru import logger

from framework.common.exception import ServiceException
from framework.starter_database.public import (
    AfterCommitException,
    DatabaseException,
    SessionProvider,
)
from framework.starter_di.public import Inject, service
from framework.starter_security.public import SecurityException
from module_im.controller.service_vo import (
    ActionReqVO,
    ActionRespVO,
    AgentRespVO,
    ShiftRespVO,
    TransferReqVO,
)
from module_im.dal.dataobject.im_agent_state_do import ImAgentStateDO
from module_im.dal.dataobject.im_config_do import ImConfigDO
from module_im.dal.dataobject.im_participant_do import ImParticipantDO
from module_im.dal.dataobject.im_reception_do import ImReceptionDO
from module_im.dal.dataobject.im_service_event_do import ImServiceEventDO
from module_im.dal.dataobject.im_service_session_do import ImServiceSessionDO
from module_im.dal.mapper.im_config_mapper import ImConfigMapper
from module_im.dal.mapper.im_participant_mapper import ImParticipantMapper
from module_im.dal.mapper.im_reception_mapper import ImReceptionMapper
from module_im.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_im.service.desk.access import ServiceAccess, iso, now
from module_im.service.desk.timeline import ServiceTimeline


@service
class ServiceDispatch:
    database: SessionProvider = Inject()
    access: ServiceAccess = Inject()
    timeline: ServiceTimeline = Inject()
    configs: ImConfigMapper = Inject()
    receptions: ImReceptionMapper = Inject()
    participants: ImParticipantMapper = Inject()

    @staticmethod
    def number(config: ImConfigDO) -> int:
        config.dispatch_no += 1
        return config.dispatch_no

    def shift(self, agent: ImAgentStateDO | None, config: ImConfigDO, count: int) -> ShiftRespVO:
        return ShiftRespVO(
            accepting=self.access.on_shift(agent),
            lease_version=0 if agent is None else agent.lease_version,
            lease_until=None if agent is None else iso(agent.lease_until),
            assignment_mode=config.assignment_mode,
            max_concurrent_per_agent=config.max_concurrent_per_agent,
            active_count=count,
        )

    async def online(self, version: int) -> ShiftRespVO:
        account = self.access.account("admin")
        await self.recover(expired_only=True)
        revision, _ = await self.access.require_agent(account)
        async with self.database.transaction():
            config = await self.configs.lock()
            active = await self.access.sessions.active(account, lock=True)
            agent = await self.access.agents.find(account, lock=True)
            await self.access.verify_revision(revision)
            if (0 if agent is None else agent.lease_version) != version:
                raise ServiceException(Errors.LEASE_EXPIRED)
            if agent is None:
                agent = await self.access.agents.insert(
                    ImAgentStateDO(
                        agent_id=account,
                        lease_version=1,
                        family_tag=self.access.family(),
                        accepting=True,
                        lease_until=now() + timedelta(seconds=90),
                    )
                )
            else:
                if agent.accepting and agent.lease_until <= now():
                    await self._release(agent, active, "expired")
                    active = []
                agent.lease_version += 1
                agent.accepting = True
                agent.family_tag = self.access.family()
                agent.lease_until = now() + timedelta(seconds=90)
            self.schedule(config.assignment_mode)
            return self.shift(agent, config, len(active))

    async def heartbeat(self, version: int) -> ShiftRespVO:
        revision, _ = await self.access.require_agent(self.access.account("admin"))
        async with self.database.transaction():
            agent = await self.access.require_shift(revision, version, lock=True)
            agent.lease_until = now() + timedelta(seconds=90)
            config = await self.configs.get_config()
            self.schedule(config.assignment_mode)
            return self.shift(
                agent,
                config,
                len(await self.access.sessions.active(agent.agent_id)),
            )

    async def offline(self, version: int) -> ShiftRespVO:
        account = self.access.account("admin")
        revision, _ = await self.access.require_agent(account)
        async with self.database.transaction():
            config = await self.configs.lock()
            active = await self.access.sessions.active(account, lock=True)
            agent = await self.access.require_shift(revision, version, lock=True)
            await self._release(agent, active, "offline")
            self.schedule(config.assignment_mode)
            return self.shift(agent, config, 0)

    async def _release(
        self, agent: ImAgentStateDO, rows: list[ImServiceSessionDO], reason: str
    ) -> None:
        agent.accepting = False
        if reason == "expired":
            logger.info(
                "IM_LEASE_EXPIRED delay_seconds={}",
                int((now() - agent.lease_until).total_seconds()),
            )
        agent.lease_until = now()
        for row in rows:
            await self.close(row, reason, requeue=True)

    async def sweep(self) -> int:
        count = await self._recover(expired_only=False)
        after = 0
        while ids := await self.access.sessions.open_members(after):
            valid = await self.access.members.eligible_service_ids(ids)
            for member in ids:
                if member in valid:
                    continue
                async with self.database.transaction():
                    await self.configs.lock()
                    row = await self.access.sessions.find(
                        ImServiceSessionDO.member_id == member, lock=True
                    )
                    if row.state != "ended" and not await self.access.members.eligible_service_ids(
                        [member]
                    ):
                        await self.close(row, "member_unavailable")
                        count += 1
            after = ids[-1]
        await self.distribute()
        return count

    async def recover(self, *, expired_only: bool = False) -> int:
        count = await self._recover(expired_only=expired_only)
        if count and (await self.configs.get_config()).assignment_mode == "auto":
            await self.trigger()
        return count

    async def _recover(self, *, expired_only: bool) -> int:
        """候选只作提示，锁内按当前代次、到期时间和授权复核。"""
        after = count = 0
        # 正常请求只扫描到期租约，授权变动回调和分钟任务复核全部在岗资格。
        cutoff = now() if expired_only else None
        while batch := await self.access.agents.accepting(after, 100, expired_at=cutoff):
            for item in batch:
                after = item.agent_id
                revoked_at = None
                if item.lease_until > now():
                    revoked_at, name = await self.access.eligibility(after)
                    if name is not None:
                        continue
                async with self.database.transaction():
                    await self.configs.lock()
                    rows = await self.access.sessions.active(after, lock=True)
                    agent = await self.access.agents.find(after, lock=True)
                    if not agent.accepting:
                        continue
                    if agent.lease_until <= now():
                        reason = "expired"
                    elif (
                        revoked_at is not None
                        and revoked_at == await self.access.permissions.current_revision()
                    ):
                        reason = "revoked"
                    else:
                        continue
                    await self._release(agent, rows, reason)
                    count += len(rows)
        return count

    def schedule(self, mode: str) -> None:
        if mode == "auto":
            self.database.after_commit(self.trigger, required=True, name="im-service-dispatch")

    async def trigger(self) -> None:
        # 触发者的写入已提交。调度故障保留等待行，由心跳和分钟任务续办。
        try:
            await self.access.execution.run_workload(
                "module_im", self.distribute, capability="im.service.dispatch"
            )
        except (TimeoutError, DatabaseException, SecurityException, ServiceException) as error:
            logger.warning("IM_SERVICE_DISPATCH_FAILED type={}", type(error).__name__)

    async def _profiles(self) -> dict[int, tuple[int, str | None]]:
        # 独立鉴权需要另一条连接，必须在占用写连接之前完成。
        return {
            agent.agent_id: await self.access.eligibility(agent.agent_id)
            for agent in await self.access.agents.online()
        }

    @staticmethod
    def _available(
        seats: list[ImAgentStateDO],
        profiles: dict[int, tuple[int, str | None]],
        loads: dict[int, int],
        limit: int,
    ) -> list[tuple[int, ImAgentStateDO, str]]:
        candidates = []
        for seat in seats:
            _, name = profiles[seat.agent_id]
            # 没有接待行的客服负载为零。
            count = loads[seat.agent_id] if seat.agent_id in loads else 0
            if name is not None and seat.lease_until > now() and count < limit:
                candidates.append((count, seat, name))
        return candidates

    async def agents(self) -> list[AgentRespVO]:
        account = self.access.account("admin")
        revision, _ = await self.access.require_agent(account)
        await self.access.require_shift(revision)
        profiles = await self._profiles()
        async with self.database.transaction():
            await self.access.require_shift(revision)
            seats = [
                seat
                for seat in await self.access.agents.online()
                if seat.agent_id != account
                and seat.agent_id in profiles
                and profiles[seat.agent_id][0] == revision
            ]
            limit = (await self.configs.get_config()).max_concurrent_per_agent
            loads = await self.access.sessions.loads()
            return [
                AgentRespVO(agent_id=seat.agent_id, name=name, remaining=limit - count)
                for count, seat, name in self._available(seats, profiles, loads, limit)
            ]

    async def distribute(self) -> None:
        # 每笔只处理一个队首。中断后以已提交的等待行继续，不在内存保留游标。
        if (await self.configs.get_config()).assignment_mode != "auto":
            return
        await self._recover(expired_only=True)
        if await self.access.sessions.head() is None:
            return
        profiles = None
        for _ in range(100):
            if profiles is None:
                profiles = await self._profiles()
            async with self.database.transaction():
                config = await self.configs.lock()
                if config.assignment_mode != "auto":
                    return
                row = await self.access.sessions.head(lock=True)
                if row is None:
                    return
                loads = await self.access.sessions.locked_loads()
                seats = await self.access.agents.online(lock=True)
                revision = await self.access.permissions.current_revision()
                if any(
                    a.agent_id not in profiles or profiles[a.agent_id][0] != revision for a in seats
                ):
                    # 资格快照已过期，释放全体锁后再取，不跳过新上线者。
                    profiles = None
                    continue
                if not await self.access.members.eligible_service_ids([row.member_id]):
                    await self.close(row, "member_unavailable")
                    continue
                available = self._available(seats, profiles, loads, config.max_concurrent_per_agent)
                if not available:
                    return
                # TODO(module_ai)：三期在分配时支持 AI 先接待再转人工、AI 全程接待和人工随时接管。
                _, agent, name = min(
                    available,
                    key=lambda item: (
                        item[0],
                        item[1].last_assigned_no is not None,
                        item[1].last_assigned_no,
                        item[1].agent_id,
                    ),
                )
                await self._receive(row, agent, config, "auto", name)

    async def _finish(self, row: ImServiceSessionDO, at: datetime, reason: str) -> None:
        reception = await self.receptions.lock(row.current_reception_id)
        if (
            reception is None
            or reception.ended_at is not None
            or reception.agent_id != row.current_agent_id
            or reception.conversation_id != row.conversation_id
            or reception.round_no != row.round_no
        ):
            raise ServiceException(Errors.STATE_CONFLICT)
        reception.ended_at = at
        reception.end_reason = reason

    async def close(
        self,
        row: ImServiceSessionDO,
        reason: str,
        *,
        requeue: bool = False,
        request_id: str | None = None,
        name: str | None = None,
    ) -> ImServiceEventDO:
        conversation = await self.timeline.conversations.lock(row.conversation_id)
        previous, segment = row.current_agent_id, row.current_reception_id
        at = now()
        if row.state == "serving":
            await self._finish(row, at, reason)
            if name is None:
                start = await self.timeline.events.at_version(
                    row.conversation_id, row.version, lock=True
                )
                if start.to_reception_id != segment or start.to_agent_id != previous:
                    raise ServiceException(Errors.STATE_CONFLICT)
                name = start.to_name
        row.state = "waiting" if requeue else "ended"
        row.ended_at = None if requeue else at
        row.current_agent_id = row.current_reception_id = None
        event = await self.timeline.event(
            row,
            conversation,
            "requeue" if requeue else "end",
            request_id=request_id,
            old_agent=previous,
            old_segment=segment,
            from_name=name,
            reason=reason,
        )
        self.timeline.notifier.register(row, event.seq, refresh=True, previous=previous)
        return event

    async def handle(self, req: ActionReqVO, kind: str) -> ActionRespVO:
        account = self.access.account("admin")
        if kind == "claim":
            await self.recover(expired_only=True)
            # 先独立提交失效队首的收尾，不让后续领取冲突回滚清理。
            while (head := await self.access.sessions.head()) is not None:
                if await self.access.members.eligible_service_ids([head.member_id]):
                    break
                async with self.database.transaction():
                    await self.configs.lock()
                    invalid = await self.access.sessions.find(
                        ImServiceSessionDO.member_id == head.member_id, lock=True
                    )
                    if (
                        invalid.state == "waiting"
                        and not await self.access.members.eligible_service_ids([head.member_id])
                    ):
                        await self.close(invalid, "member_unavailable")
        revision, name = await self.access.require_agent(account)
        if isinstance(req, TransferReqVO):
            target_revision, target_name = await self.access.eligibility(req.target_agent_id)
        receipt = None
        try:
            async with self.database.transaction():
                config = await self.configs.lock()
                row = await self.access.sessions.find(
                    ImServiceSessionDO.conversation_id == req.conversation_id, lock=True
                )
                if row is None:
                    raise ServiceException(Errors.CONVERSATION_UNAVAILABLE)
                if kind == "claim":
                    head = await self.access.sessions.head(lock=True)
                    loads = await self.access.sessions.locked_loads(account)
                if isinstance(req, TransferReqVO):
                    loads = await self.access.sessions.locked_loads(req.target_agent_id)
                    seats = {}
                    for uid in sorted({account, req.target_agent_id}):
                        seats[uid] = await self.access.agents.find(uid, lock=True)
                    agent = seats[account]
                    target = seats[req.target_agent_id]
                    self.access.check_shift(agent, req.lease_version)
                    await self.access.verify_revision(revision)
                else:
                    agent = await self.access.require_shift(revision, req.lease_version, lock=True)
                await self.access.member(row.member_id)
                prior = await self.timeline.events.by_key(f"admin:{account}:{req.request_id}")
                if prior is not None:
                    if (
                        prior.event_type != kind
                        or prior.conversation_id != row.conversation_id
                        or prior.expected_version != req.expected_version
                        or (
                            isinstance(req, TransferReqVO)
                            and prior.to_agent_id != req.target_agent_id
                        )
                    ):
                        raise ServiceException(Errors.REQUEST_ID_CONFLICT)
                    if kind == "claim" and row.current_agent_id != account:
                        raise ServiceException(Errors.CONVERSATION_UNAVAILABLE)
                    return self.timeline.action(prior, req.request_id)
                if (
                    await self.timeline.messages.service_request("admin", account, req.request_id)
                    is not None
                ):
                    raise ServiceException(Errors.REQUEST_ID_CONFLICT)
                if kind != "claim" and (row.state != "serving" or row.current_agent_id != account):
                    raise ServiceException(Errors.CONVERSATION_UNAVAILABLE)
                if row.version != req.expected_version:
                    raise ServiceException(Errors.STATE_CONFLICT)
                if kind == "end":
                    event = await self.close(row, "end", request_id=req.request_id, name=name)
                elif isinstance(req, TransferReqVO):
                    if (
                        account == req.target_agent_id
                        or target_revision != revision
                        or target_name is None
                        or target is None
                        or not target.accepting
                        or target.lease_until <= now()
                        or loads[target.agent_id] >= config.max_concurrent_per_agent
                    ):
                        raise ServiceException(Errors.AGENT_UNAVAILABLE)
                    event = await self._receive(
                        row,
                        target,
                        config,
                        "transfer",
                        target_name,
                        request_id=req.request_id,
                        from_name=name,
                    )
                else:
                    if (
                        config.assignment_mode != "claim"
                        or row.state != "waiting"
                        or head is None
                        or head.conversation_id != row.conversation_id
                    ):
                        raise ServiceException(Errors.NOT_HEAD)
                    if loads[account] >= config.max_concurrent_per_agent:
                        raise ServiceException(Errors.AGENT_UNAVAILABLE)
                    event = await self._receive(
                        row, agent, config, "claim", name, request_id=req.request_id
                    )
                if kind != "claim":
                    self.schedule(config.assignment_mode)
                receipt = self.timeline.action(event, req.request_id)
        except AfterCommitException:
            if receipt is None:
                raise
            logger.warning("IM_SERVICE_ACTION_AFTER_COMMIT_FAILED")
        return receipt

    async def _receive(
        self,
        row: ImServiceSessionDO,
        agent: ImAgentStateDO,
        config: ImConfigDO,
        kind: str,
        name: str,
        *,
        request_id: str | None = None,
        from_name: str | None = None,
    ) -> ImServiceEventDO:
        previous, segment = row.current_agent_id, row.current_reception_id
        conversation = await self.timeline.conversations.lock(row.conversation_id)
        at = now()
        if agent.lease_until <= at:
            raise ServiceException(Errors.AGENT_UNAVAILABLE)
        if kind == "transfer":
            await self._finish(row, at, "transfer")
        if not await self.participants.count(
            ImParticipantDO.conversation_id == row.conversation_id,
            ImParticipantDO.domain == "admin",
            ImParticipantDO.account_id == agent.agent_id,
        ):
            await self.participants.insert(
                ImParticipantDO(
                    conversation_id=row.conversation_id, domain="admin", account_id=agent.agent_id
                )
            )
        # TODO(module_ai)：三期 AI 先接待再转人工或 AI 全程接待时，允许人工随时接管，同轮记录交接线。
        reception = await self.receptions.insert(
            ImReceptionDO(
                conversation_id=row.conversation_id,
                round_no=row.round_no,
                receiver_type="human",
                agent_id=agent.agent_id,
                start_kind=kind,
                started_at=at,
            )
        )
        row.state = "serving"
        row.current_agent_id = agent.agent_id
        row.current_reception_id = reception.id
        agent.last_assigned_no = self.number(config)
        event = await self.timeline.event(
            row,
            conversation,
            kind,
            request_id=request_id,
            to_name=name,
            old_agent=previous,
            old_segment=segment,
            from_name=from_name,
        )
        self.timeline.notifier.register(row, event.seq, refresh=True, previous=previous)
        return event

from framework.common.exception import ServiceException
from framework.common.page import DataPaginator, PageQuery, PageResult
from framework.starter_database.public import SessionProvider
from framework.starter_di.public import Inject, service
from module_im.controller.service_vo import (
    Current,
    CurrentServingRespVO,
    CurrentWaitingRespVO,
    EndedRespVO,
    EnterReqVO,
    EnterRespVO,
    ReceptionRespVO,
    WaitingRespVO,
    WorkbenchRespVO,
)
from module_im.dal.dataobject.im_conversation_do import ImConversationDO
from module_im.dal.dataobject.im_participant_do import ImParticipantDO
from module_im.dal.dataobject.im_service_session_do import ImServiceSessionDO
from module_im.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_im.service.desk.access import ServiceAccess, iso, now
from module_im.service.desk.dispatch import ServiceDispatch
from module_im.service.desk.timeline import ServiceTimeline


@service
class ServiceWorkbench:
    database: SessionProvider = Inject()
    paginator: DataPaginator = Inject()
    access: ServiceAccess = Inject()
    timeline: ServiceTimeline = Inject()
    dispatch: ServiceDispatch = Inject()

    async def enter(self, req: EnterReqVO) -> EnterRespVO:
        member = self.access.account("member")
        async with self.database.transaction():
            config = await self.dispatch.configs.lock()
            row = await self.access.sessions.find(ImServiceSessionDO.member_id == member, lock=True)
            await self.access.member(member)
            event = await self.timeline.events.by_key(f"member:{member}:{req.request_id}")
            msg = await self.timeline.messages.service_request("member", member, req.request_id)
            if event is not None or msg is not None:
                if (
                    row is None
                    or event is None
                    or msg is None
                    or event.event_type not in ("enter", "reenter")
                    or event.expected_version != req.expected_version
                    or event.conversation_id != row.conversation_id
                    or msg.conversation_id != row.conversation_id
                    or msg.text != req.text
                ):
                    raise ServiceException(Errors.REQUEST_ID_CONFLICT)
                return EnterRespVO(
                    **self.timeline.action(event, req.request_id).model_dump(),
                    message=self.timeline.receipt(msg),
                )
            if row is None:
                if req.expected_version != 0:
                    raise ServiceException(Errors.STATE_CONFLICT)
                conversation = await self.timeline.conversations.insert(
                    ImConversationDO(scope_key=f"service:{member}", last_seq=0)
                )
                await self.dispatch.participants.insert(
                    ImParticipantDO(
                        conversation_id=conversation.id, domain="member", account_id=member
                    )
                )
                row = await self.access.sessions.insert(
                    ImServiceSessionDO(
                        conversation_id=conversation.id,
                        member_id=member,
                        round_no=1,
                        version=0,
                        state="waiting",
                        queue_no=self.dispatch.number(config),
                        queued_at=now(),
                    )
                )
                kind = "enter"
            else:
                if row.state != "ended" or row.version != req.expected_version:
                    raise ServiceException(Errors.STATE_CONFLICT)
                conversation = await self.timeline.conversations.lock(row.conversation_id)
                row.round_no += 1
                row.state = "waiting"
                row.ended_at = None
                row.queue_no = self.dispatch.number(config)
                row.queued_at = now()
                kind = "reenter"
            event = await self.timeline.event(row, conversation, kind, request_id=req.request_id)
            receipt = await self.timeline.append(conversation, req.request_id, req.text)
            self.timeline.notifier.register(row, conversation.last_seq, refresh=True)
            self.dispatch.schedule(config.assignment_mode)
            return EnterRespVO(
                **self.timeline.action(event, req.request_id).model_dump(), message=receipt
            )

    async def current(self) -> Current | None:
        member = self.access.account("member")
        await self.dispatch.recover(expired_only=True)
        async with self.database.transaction():
            await self.access.member(member)
            row = await self.access.sessions.find(ImServiceSessionDO.member_id == member)
            if row is None:
                return None
            conversation = await self.timeline.conversations.select_by_id(row.conversation_id)
            fields = dict(
                conversation_id=row.conversation_id,
                round_no=row.round_no,
                version=row.version,
                last_seq=conversation.last_seq,
                state=row.state,
            )
            if row.state == "ended":
                return EndedRespVO(**fields)
            if row.state == "waiting":
                ahead = await self.access.sessions.count(
                    ImServiceSessionDO.state == "waiting",
                    ImServiceSessionDO.queue_no < row.queue_no,
                )

        # 跨域查询在会员快照释放连接后执行。
        if row.state == "serving":
            _, name = await self.access.require_agent(row.current_agent_id)
            return CurrentServingRespVO(**fields, agent_name=name)
        after = 0
        while batch := await self.access.agents.accepting(after, 100):
            for agent in batch:
                after = agent.agent_id
                if agent.lease_until > now():
                    _, name = await self.access.eligibility(after)
                    if name is not None:
                        return CurrentWaitingRespVO(
                            **fields, ahead_count=ahead, has_online_agent=True
                        )
        return CurrentWaitingRespVO(**fields, ahead_count=ahead, has_online_agent=False)

    async def workbench(self, query: PageQuery) -> WorkbenchRespVO:
        account = self.access.account("admin")
        await self.dispatch.recover(expired_only=True)
        revision, _ = await self.access.require_agent(account)
        async with self.database.transaction():
            await self.access.verify_revision(revision)
            agent = await self.access.agents.find(account)
            config = await self.dispatch.configs.get_config()
            on_shift = self.access.on_shift(agent)
            rows = await self.access.sessions.active(account) if on_shift else []
            active_page = self.paginator.paginate_list(rows, query)
            serving = PageResult[ReceptionRespVO].empty()
            waiting = PageResult[WaitingRespVO].empty()
            if on_shift:
                marks = await self.access.sessions.reception_marks(
                    [row.current_reception_id for row in active_page.items]
                )
                waiting_page = await self.access.sessions.waiting_page(query)
                members = await self.access.members.get_user_map(
                    {row.member_id for row in (*active_page.items, *waiting_page.items)}
                )
                serving = active_page.map(
                    lambda v: ReceptionRespVO(
                        member_nickname=members[v.member_id].nickname,
                        conversation_id=v.conversation_id,
                        state=v.state,
                        round_no=v.round_no,
                        queue_no=v.queue_no,
                        last_seq=marks[v.current_reception_id][0],
                        start_kind=marks[v.current_reception_id][1],
                        version=v.version,
                    )
                )
                waiting = waiting_page.map(
                    lambda v: WaitingRespVO(
                        member_nickname=members[v.member_id].nickname,
                        conversation_id=v.conversation_id,
                        state=v.state,
                        round_no=v.round_no,
                        queue_no=v.queue_no,
                        queued_at=iso(v.queued_at),
                        version=v.version,
                    )
                )
            shift = self.dispatch.shift(agent, config, serving.total)
            return WorkbenchRespVO(
                **shift.model_dump(),
                waiting=waiting,
                serving=serving,
            )

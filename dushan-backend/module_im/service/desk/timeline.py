from loguru import logger

from framework.common.exception import ServiceException
from framework.starter_database.public import (
    AfterCommitException,
    DatabaseErrorCodes,
    DatabaseException,
    SessionProvider,
)
from framework.starter_di.public import Inject, service
from module_im.controller.admin.vo import MessageListReqVO, SendReceiptRespVO
from module_im.controller.service_vo import (
    ActionRespVO,
    EventRespVO,
    ReplyReqVO,
    ServiceHistoryRespVO,
    ServiceSendReqVO,
    ServiceTextRespVO,
)
from module_im.dal.dataobject.im_conversation_do import ImConversationDO
from module_im.dal.dataobject.im_message_do import ImMessageDO
from module_im.dal.dataobject.im_service_event_do import ImServiceEventDO
from module_im.dal.dataobject.im_service_session_do import ImServiceSessionDO
from module_im.dal.mapper.im_conversation_mapper import ImConversationMapper
from module_im.dal.mapper.im_message_mapper import ImMessageMapper
from module_im.dal.mapper.im_service_event_mapper import ImServiceEventMapper
from module_im.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_im.service.desk.access import ServiceAccess, iso, now
from module_im.service.desk.notify import ServiceNotifier


@service
class ServiceTimeline:
    access: ServiceAccess = Inject()
    database: SessionProvider = Inject()
    conversations: ImConversationMapper = Inject()
    events: ImServiceEventMapper = Inject()
    messages: ImMessageMapper = Inject()
    notifier: ServiceNotifier = Inject()

    @staticmethod
    def next_seq(conversation: ImConversationDO) -> int:
        conversation.last_seq += 1
        return conversation.last_seq

    @staticmethod
    def action(row: ImServiceEventDO, request_id: str) -> ActionRespVO:
        return ActionRespVO(
            conversation_id=row.conversation_id,
            version=row.version,
            action=row.event_type,
            request_id=request_id,
        )

    @staticmethod
    def receipt(row: ImMessageDO) -> SendReceiptRespVO:
        return SendReceiptRespVO(
            message_id=row.id,
            conversation_id=row.conversation_id,
            seq=row.seq,
            request_id=row.request_id,
            create_time=iso(row.create_time),
        )

    async def event(
        self,
        row: ImServiceSessionDO,
        conversation: ImConversationDO,
        kind: str,
        *,
        request_id: str | None = None,
        old_agent: int | None = None,
        old_segment: int | None = None,
        from_name: str | None = None,
        to_name: str | None = None,
        reason: str | None = None,
    ) -> ImServiceEventDO:
        if request_id is None:
            if reason == "offline":
                domain, account = "admin", old_agent
            else:
                domain, account = "system", None
            key = f"system:{row.conversation_id}:{row.version}:{kind}"
        else:
            identity = self.access.security.require()
            domain, account = identity.domain, int(identity.account_id)
            key = f"{domain}:{account}:{request_id}"
        row.version += 1
        return await self.events.insert(
            ImServiceEventDO(
                conversation_id=row.conversation_id,
                seq=self.next_seq(conversation),
                version=row.version,
                expected_version=row.version - 1,
                round_no=row.round_no,
                event_type=kind,
                operation_key=key,
                actor_type=domain,
                actor_id=account,
                from_reception_id=old_segment,
                to_reception_id=row.current_reception_id,
                from_agent_id=old_agent,
                to_agent_id=row.current_agent_id,
                from_name=from_name,
                to_name=to_name,
                reason=reason,
                event_time=now(),
            )
        )

    async def append(
        self, conversation: ImConversationDO, request_id: str, text: str
    ) -> SendReceiptRespVO:
        identity = self.access.security.require()
        account = int(identity.account_id)
        await self.messages.insert(
            ImMessageDO(
                conversation_id=conversation.id,
                seq=self.next_seq(conversation),
                sender_domain=identity.domain,
                sender_id=account,
                request_id=request_id,
                text=text,
            )
        )
        return self.receipt(
            await self.messages.service_request(identity.domain, account, request_id)
        )

    async def action_result(self, request_id: str) -> ActionRespVO | None:
        identity = self.access.security.require()
        account = self.access.account(identity.domain)
        revision = await self.access.caller_revision()
        async with self.database.transaction():
            if identity.domain == "admin":
                await self.access.verify_revision(revision)
            else:
                await self.access.member(account)
            event = await self.events.by_key(f"{identity.domain}:{account}:{request_id}")
            if event is None:
                return None
            if event.event_type in ("end", "transfer"):
                # 结束或转出者只可核对最小动作回执，会员封存后连回执也不可访问。
                row = await self.access.sessions.find(
                    ImServiceSessionDO.conversation_id == event.conversation_id
                )
                await self.access.member(row.member_id)
            else:
                await self.access.readable(event.conversation_id, revision)
            return self.action(event, request_id)

    async def send_result(self, request_id: str) -> SendReceiptRespVO | None:
        identity = self.access.security.require()
        account = self.access.account(identity.domain)
        revision = await self.access.caller_revision()
        async with self.database.transaction():
            if identity.domain == "admin":
                await self.access.require_shift(revision)
            else:
                await self.access.member(account)
            msg = await self.messages.service_request(identity.domain, account, request_id)
            if msg is None:
                return None
            await self.access.readable(msg.conversation_id, revision)
            return self.receipt(msg)

    async def send(self, req: ServiceSendReqVO | ReplyReqVO) -> SendReceiptRespVO:
        identity = self.access.security.require()
        account = self.access.account("admin" if isinstance(req, ReplyReqVO) else "member")
        revision = await self.access.caller_revision()
        receipt = None
        try:
            async with self.database.transaction():
                row = await self.access.readable(
                    req.conversation_id,
                    revision,
                    write=True,
                    lease=req.lease_version if isinstance(req, ReplyReqVO) else None,
                )
                conversation = await self.conversations.lock(row.conversation_id)
                key = f"{identity.domain}:{account}:{req.request_id}"
                if await self.events.by_key(key) is not None:
                    raise ServiceException(Errors.REQUEST_ID_CONFLICT)
                prior = await self.messages.service_request(
                    identity.domain, account, req.request_id
                )
                if prior is not None:
                    if (
                        prior.conversation_id != row.conversation_id
                        or prior.text != req.text
                        or await self.events.message_version(prior.conversation_id, prior.seq)
                        != req.expected_version
                    ):
                        raise ServiceException(Errors.REQUEST_ID_CONFLICT)
                    return self.receipt(prior)
                if row.state == "ended" or req.expected_version != row.version:
                    raise ServiceException(Errors.STATE_CONFLICT)
                receipt = await self.append(conversation, req.request_id, req.text)
                self.notifier.register(row, conversation.last_seq, refresh=False)
        except AfterCommitException:
            if receipt is None:
                raise
            logger.warning("IM_SERVICE_SEND_AFTER_COMMIT_FAILED")
        except DatabaseException as exc:
            if (
                exc.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION
                and exc.outcome == "rolled_back"
            ):
                raise ServiceException(Errors.REQUEST_ID_CONFLICT) from None
            raise
        return receipt

    async def history(self, req: MessageListReqVO) -> ServiceHistoryRespVO:
        revision = await self.access.caller_revision()
        async with self.database.transaction():
            snapshot = await self.access.sessions.history_snapshot(req.conversation_id)
            if snapshot is None:
                raise ServiceException(Errors.CONVERSATION_UNAVAILABLE)
            row, last_seq = snapshot
            await self.access.check_readable(row, revision)
            keys = await self.events.history_keys(req, last_seq)
            messages = {
                v.id: v
                for v in await self.messages.select_by_ids(
                    [uid for kind, uid, _ in keys if kind == "text"]
                )
            }
            events = {
                v.id: v
                for v in await self.events.select_by_ids(
                    [uid for kind, uid, _ in keys if kind == "system"]
                )
            }
            items = []
            name = await self.events.last_agent(req.conversation_id, keys[0][2]) if keys else None
            for kind, uid, seq in keys:
                if kind == "system":
                    e = events[uid]
                    name = e.to_name
                    items.append(
                        EventRespVO(
                            kind="system",
                            id=uid,
                            seq=seq,
                            created_at=iso(e.event_time),
                            event_type=e.event_type,
                            round_no=e.round_no,
                            from_name=e.from_name,
                            to_name=e.to_name,
                        )
                    )
                else:
                    msg = messages[uid]
                    items.append(
                        ServiceTextRespVO(
                            kind="text",
                            id=uid,
                            seq=seq,
                            created_at=iso(msg.create_time),
                            sender_domain=msg.sender_domain,
                            sender_name=name if msg.sender_domain == "admin" else None,
                            text=msg.text,
                        )
                    )
            return ServiceHistoryRespVO(version=row.version, last_seq=last_seq, items=items)

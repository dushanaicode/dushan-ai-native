import asyncio
from functools import cached_property, partial

from loguru import logger

from framework.common.exception import ServiceException
from framework.common.exception.exceptions.rate_limit_exception import RateLimitException
from framework.starter_database.public import (
    AfterCommitException,
    DatabaseErrorCodes,
    DatabaseException,
    SessionProvider,
)
from framework.starter_di.public import Inject, service
from framework.starter_security.public import LoginSession, SecurityContext
from module_im.controller.admin.vo import (
    MessageListReqVO,
    MessageListRespVO,
    MessageRespVO,
    SendMessageReqVO,
    SendReceiptRespVO,
)
from module_im.dal.dataobject.im_message_do import ImMessageDO
from module_im.dal.mapper.im_conversation_mapper import ImConversationMapper
from module_im.dal.mapper.im_message_mapper import ImMessageMapper
from module_im.definitions.constants.error_code_constants import ErrorCodeConstants
from module_im.service.conversation.im_conversation_access_service import (
    ImConversationAccessService,
)
from module_im.service.message.im_message_service import ImMessageService
from module_im.service.realtime.im_realtime_service import ImRealtimeService


@service(interface=ImMessageService)
class ImMessageServiceImpl(ImMessageService):
    database: SessionProvider = Inject()
    security: SecurityContext = Inject()
    access: ImConversationAccessService = Inject()
    conversations: ImConversationMapper = Inject()
    messages: ImMessageMapper = Inject()
    realtime: ImRealtimeService = Inject()
    SEND_WAIT_SECONDS = 3

    @staticmethod
    def _receipt(row: ImMessageDO) -> SendReceiptRespVO:
        return SendReceiptRespVO(
            message_id=row.id,
            conversation_id=row.conversation_id,
            seq=row.seq,
            request_id=row.request_id,
            create_time=row.create_time.isoformat(timespec="seconds"),
        )

    def _replay(self, row: ImMessageDO, req: SendMessageReqVO) -> SendReceiptRespVO:
        if row.conversation_id != req.conversation_id or row.text != req.text:
            raise ServiceException(ErrorCodeConstants.REQUEST_ID_CONFLICT)
        return self._receipt(row)

    @cached_property
    def _send_slots(self) -> asyncio.Semaphore:
        # 发送事务、权限复核和提交后两端的实时投递都要借连接，溢出连接留给其他请求。
        settings = self.database.settings
        primary = next(source for source in settings.sources if source.role == "primary")
        pool = settings.pool if primary.pool is None else primary.pool
        return asyncio.Semaphore(max(1, pool.size // 4))

    async def send(self, req: SendMessageReqVO) -> SendReceiptRespVO:
        sender = self.security.require()
        # 在事务前排队，不占连接。前端 10 秒超时，最多等 3 秒，给写入和响应留出时间。
        slots = self._send_slots
        try:
            async with asyncio.timeout(self.SEND_WAIT_SECONDS):
                await slots.acquire()
        except TimeoutError as error:
            raise RateLimitException() from error
        try:
            return await self._send(req, sender)
        finally:
            slots.release()

    async def _send(self, req: SendMessageReqVO, sender: LoginSession) -> SendReceiptRespVO:
        account = int(sender.account_id)
        # 预检事务在等待行锁前结束，避免 MySQL 可重复读沿用等待前的快照。
        async with self.database.transaction():
            await self.access.require_conversation(req.conversation_id)
        receipt = None
        try:
            async with self.database.transaction():
                conversation = await self.conversations.lock(req.conversation_id)
                if conversation is None:
                    raise ServiceException(ErrorCodeConstants.CONVERSATION_UNAVAILABLE)
                await self.access.require_conversation(req.conversation_id)
                prior = await self.messages.service_request("admin", account, req.request_id)
                if prior is not None:
                    return self._replay(prior, req)
                conversation.last_seq += 1
                await self.messages.insert(
                    ImMessageDO(
                        conversation_id=conversation.id,
                        seq=conversation.last_seq,
                        sender_domain="admin",
                        sender_id=account,
                        request_id=req.request_id,
                        text=req.text,
                    )
                )
                # 数据库的时间精度可能与 ORM 中未回读的审计值不同。
                row = await self.messages.by_request(account, req.request_id)
                receipt = self._receipt(row)
                self.database.after_commit(
                    partial(
                        self.realtime.notify_committed,
                        sender=sender,
                        conversation_id=row.conversation_id,
                        seq=row.seq,
                    ),
                    required=True,
                    name="im-message",
                )
        except AfterCommitException:
            if receipt is None:
                raise
            logger.warning("im-message after_commit_failed")
        except DatabaseException as error:
            if (
                error.error_code is not DatabaseErrorCodes.UNIQUE_VIOLATION
                or error.outcome != "rolled_back"
            ):
                raise
            async with self.database.transaction():
                await self.access.require_conversation(req.conversation_id)
                prior = await self.messages.service_request("admin", account, req.request_id)
                if prior is None:
                    raise
                return self._replay(prior, req)
        return receipt

    async def send_result(self, request_id: str) -> SendReceiptRespVO | None:
        async with self.database.transaction():
            account = int(self.security.require().account_id)
            row = await self.messages.by_request(account, request_id)
            if row is None:
                return None
            await self.access.require_conversation(row.conversation_id)
            return self._receipt(row)

    async def history(self, req: MessageListReqVO) -> MessageListRespVO:
        async with self.database.transaction():
            conversation = await self.access.require_conversation(req.conversation_id)
            rows = await self.messages.history(req, conversation.last_seq)
            return MessageListRespVO(
                last_seq=conversation.last_seq,
                items=[
                    MessageRespVO(
                        message_id=row.id,
                        seq=row.seq,
                        sender_id=row.sender_id,
                        text=row.text,
                        create_time=row.create_time.isoformat(timespec="seconds"),
                    )
                    for row in rows
                ],
            )

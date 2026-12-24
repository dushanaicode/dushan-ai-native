from loguru import logger

from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from framework.common.page import DataPaginator, PageQuery, PageResult
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException, SessionProvider
from framework.starter_di.public import Inject, service
from framework.starter_security.public import (
    SecurityContext,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
)
from module_im.controller.admin.vo import ConversationRespVO
from module_im.dal.dataobject.im_conversation_do import ImConversationDO
from module_im.dal.dataobject.im_participant_do import ImParticipantDO
from module_im.dal.mapper.im_conversation_mapper import ImConversationMapper
from module_im.dal.mapper.im_message_mapper import ImMessageMapper
from module_im.dal.mapper.im_participant_mapper import ImParticipantMapper
from module_im.definitions.constants.error_code_constants import ErrorCodeConstants
from module_im.definitions.constants.im_constants import ImConstants
from module_im.service.conversation.im_conversation_access_service import (
    ImConversationAccessService,
)
from module_system.api.permission.permission_api import (
    MissingPeerDepartmentException,
    PermissionApi,
)
from module_system.api.user.admin_user_api import AdminUserApi
from module_system.api.user.dto.admin_user_resp_dto import AdminUserRespDTO


@service(interface=ImConversationAccessService)
class ImConversationAccessServiceImpl(ImConversationAccessService):
    database: SessionProvider = Inject()
    security: SecurityContext = Inject()
    users: AdminUserApi = Inject()
    permissions: PermissionApi = Inject()
    conversations: ImConversationMapper = Inject()
    participants: ImParticipantMapper = Inject()
    messages: ImMessageMapper = Inject()
    paginator: DataPaginator = Inject()

    def _current(self) -> int:
        session = self.security.require()
        if session.domain != "admin" or session.realm is not SecurityRealm.ACCOUNT:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return int(session.account_id)

    async def _contact(self, current: int, peer_id: int) -> AdminUserRespDTO | None:
        if current == peer_id:
            return None
        users = await self.users.get_user_map([current, peer_id])
        for account in (current, peer_id):
            if account not in users or users[account].status != StatusEnum.ENABLE.code:
                return None
            if not await self.permissions.has_any_permissions(account, ImConstants.CHAT_USE):
                return None
        if not await self.permissions.can_view_current_user(peer_id):
            return None
        return users[peer_id]

    async def _other(self, conversation_id: int, current: int) -> int | None:
        participants = await self.participants.select_list(
            ImParticipantDO.conversation_id == conversation_id
        )
        if len(participants) != 2 or any(p.domain != "admin" for p in participants):
            return None
        accounts = {p.account_id for p in participants}
        if len(accounts) != 2 or current not in accounts:
            return None
        return (accounts - {current}).pop()

    async def _authorized(
        self, conversation_id: int
    ) -> tuple[ImConversationDO, AdminUserRespDTO] | None:
        current = self._current()
        if not await self.participants.mine(current, conversation_id):
            return None
        peer_id = await self._other(conversation_id, current)
        if peer_id is None:
            return None
        peer = await self._contact(current, peer_id)
        if peer is None:
            return None
        conversation = await self.conversations.select_by_id(conversation_id)
        if conversation is None:
            return None
        return conversation, peer

    async def require_conversation(self, conversation_id: int) -> ImConversationDO:
        pair = await self._authorized(conversation_id)
        if pair is None:
            raise ServiceException(ErrorCodeConstants.CONVERSATION_UNAVAILABLE)
        return pair[0]

    @staticmethod
    def _summary(conversation: ImConversationDO, peer: AdminUserRespDTO) -> ConversationRespVO:
        return ConversationRespVO(
            conversation_id=conversation.id,
            peer_id=peer.id,
            peer_nickname=peer.nickname,
            last_seq=conversation.last_seq,
        )

    async def open_direct(self, peer_id: int) -> ConversationRespVO:
        current = self._current()
        low, high = sorted((current, peer_id))
        key = f"direct:{low}:{high}"
        try:
            async with self.database.transaction():
                peer = await self._contact(current, peer_id)
                if peer is None:
                    raise ServiceException(ErrorCodeConstants.PEER_UNAVAILABLE)
                conversation = await self.conversations.for_scope(key)
                if conversation is None:
                    conversation = await self.conversations.insert(
                        ImConversationDO(scope_key=key, last_seq=0)
                    )
                    await self.participants.insert_batch(
                        [
                            ImParticipantDO(
                                conversation_id=conversation.id, domain="admin", account_id=account
                            )
                            for account in (low, high)
                        ]
                    )
                elif await self._other(conversation.id, current) != peer_id:
                    raise ServiceException(ErrorCodeConstants.CONVERSATION_UNAVAILABLE)
                return self._summary(conversation, peer)
        except DatabaseException as error:
            if (
                error.error_code is not DatabaseErrorCodes.UNIQUE_VIOLATION
                or error.outcome != "rolled_back"
            ):
                raise
            async with self.database.transaction():
                winner = await self.conversations.for_scope(key)
                if winner is None:
                    raise
                pair = await self._authorized(winner.id)
                if pair is None or pair[1].id != peer_id:
                    raise ServiceException(ErrorCodeConstants.CONVERSATION_UNAVAILABLE) from None
                return self._summary(*pair)

    async def page(self, query: PageQuery) -> PageResult[ConversationRespVO]:
        async with self.database.transaction():
            current = self._current()
            ids = await self.participants.mine(current)
            items = []
            for conversation in await self.conversations.active(ids):
                peer_id = await self._other(conversation.id, current)
                if peer_id is None:
                    continue
                try:
                    peer = await self._contact(current, peer_id)
                except MissingPeerDepartmentException as error:
                    logger.warning(
                        "im-conversation peer_department_missing code={}", error.error_code.code
                    )
                    continue
                if peer is not None:
                    items.append(self._summary(conversation, peer))
            return self.paginator.paginate_list(items, query)

    async def delivery_targets(self, *, conversation_id: int, seq: int) -> tuple[int, int] | None:
        async with self.database.transaction():
            pair = await self._authorized(conversation_id)
            if pair is None or not 1 <= seq <= pair[0].last_seq:
                return None
            sender = await self.messages.sender(conversation_id, seq)
            current = self._current()
            peer = pair[1].id
            if sender == current:
                return current, peer
            if sender == peer:
                return peer, current
            return None

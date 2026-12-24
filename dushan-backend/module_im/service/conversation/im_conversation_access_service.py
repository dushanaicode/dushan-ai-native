from typing import Protocol, runtime_checkable

from framework.common.page import PageQuery, PageResult
from module_im.controller.admin.vo import ConversationRespVO
from module_im.dal.dataobject.im_conversation_do import ImConversationDO


@runtime_checkable
class ImConversationAccessService(Protocol):
    async def open_direct(self, peer_id: int) -> ConversationRespVO: ...
    async def page(self, query: PageQuery) -> PageResult[ConversationRespVO]: ...
    async def require_conversation(self, conversation_id: int) -> ImConversationDO: ...
    async def delivery_targets(
        self, *, conversation_id: int, seq: int
    ) -> tuple[int, int] | None: ...

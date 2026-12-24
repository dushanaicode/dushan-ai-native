from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_im.controller.admin.vo import MessageListReqVO
from module_im.dal.dataobject.im_conversation_do import ImConversationDO
from module_im.dal.dataobject.im_message_do import ImMessageDO


@mapper()
class ImMessageMapper(BaseMapper[ImMessageDO]):
    def __init__(self) -> None:
        super().__init__(ImMessageDO)

    async def by_request(self, sender_id: int, request_id: str) -> ImMessageDO | None:
        result = await self.read_from_primary(
            select(ImMessageDO)
            .join(ImConversationDO)
            .where(
                ImConversationDO.scope_key.like("direct:%"),
                ImMessageDO.sender_domain == "admin",
                ImMessageDO.sender_id == sender_id,
                ImMessageDO.request_id == request_id,
            )
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def sender(self, conversation_id: int, seq: int) -> int | None:
        result = await self.read_from_primary(
            select(ImMessageDO.sender_id).where(
                ImMessageDO.conversation_id == conversation_id,
                ImMessageDO.seq == seq,
                ImMessageDO.sender_domain == "admin",
            )
        )
        return result.scalar_one_or_none()

    async def history(self, req: MessageListReqVO, last_seq: int) -> list[ImMessageDO]:
        stmt = select(ImMessageDO).where(
            ImMessageDO.conversation_id == req.conversation_id, ImMessageDO.seq <= last_seq
        )
        if req.after_seq is not None:
            stmt = stmt.where(ImMessageDO.seq > req.after_seq).order_by(ImMessageDO.seq)
        else:
            if req.before_seq is not None:
                stmt = stmt.where(ImMessageDO.seq < req.before_seq)
            stmt = stmt.order_by(ImMessageDO.seq.desc())
        rows = list((await self.read_from_primary(stmt.limit(req.limit))).scalars())
        if req.after_seq is None:
            rows.reverse()
        return rows

    async def service_request(
        self, domain: str, sender_id: int, request_id: str
    ) -> ImMessageDO | None:
        result = await self.read_from_primary(
            select(ImMessageDO)
            .where(
                ImMessageDO.sender_domain == domain,
                ImMessageDO.sender_id == sender_id,
                ImMessageDO.request_id == request_id,
            )
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

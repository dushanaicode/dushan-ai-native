from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_im.dal.dataobject.im_conversation_do import ImConversationDO
from module_im.dal.dataobject.im_participant_do import ImParticipantDO


@mapper()
class ImParticipantMapper(BaseMapper[ImParticipantDO]):
    def __init__(self) -> None:
        super().__init__(ImParticipantDO)

    async def mine(self, account_id: int, conversation_id: int | None = None) -> list[int]:
        stmt = (
            select(ImParticipantDO.conversation_id)
            .join(ImConversationDO)
            .where(
                ImConversationDO.scope_key.like("direct:%"),
                ImParticipantDO.domain == "admin",
                ImParticipantDO.account_id == account_id,
            )
        )
        if conversation_id is not None:
            stmt = stmt.where(ImParticipantDO.conversation_id == conversation_id)
        return list((await self.read_from_primary(stmt)).scalars())

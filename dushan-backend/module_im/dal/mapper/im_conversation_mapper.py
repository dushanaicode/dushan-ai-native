from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_im.dal.dataobject.im_conversation_do import ImConversationDO


@mapper()
class ImConversationMapper(BaseMapper[ImConversationDO]):
    def __init__(self) -> None:
        super().__init__(ImConversationDO)

    async def for_scope(self, scope_key: str) -> ImConversationDO | None:
        result = await self.read_from_primary(
            select(ImConversationDO).where(ImConversationDO.scope_key == scope_key)
        )
        return result.scalar_one_or_none()

    async def lock(self, conversation_id: int) -> ImConversationDO | None:
        result = await self.execute(
            select(ImConversationDO)
            .where(ImConversationDO.id == conversation_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def active(self, ids: list[int]) -> list[ImConversationDO]:
        result = await self.read_from_primary(
            select(ImConversationDO)
            .where(ImConversationDO.id.in_(ids), ImConversationDO.last_seq > 0)
            .order_by(ImConversationDO.update_time.desc(), ImConversationDO.id.desc())
        )
        return list(result.scalars())

from __future__ import annotations

from collections import Counter

from sqlalchemy import func, select

from framework.common.page import PageQuery, PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_im.dal.dataobject.im_conversation_do import ImConversationDO
from module_im.dal.dataobject.im_reception_do import ImReceptionDO
from module_im.dal.dataobject.im_service_session_do import ImServiceSessionDO


@mapper()
class ImServiceSessionMapper(BaseMapper[ImServiceSessionDO]):
    def __init__(self) -> None:
        super().__init__(ImServiceSessionDO)

    async def find(self, condition, *, lock: bool = False) -> ImServiceSessionDO | None:
        stmt = select(ImServiceSessionDO).where(condition).execution_options(populate_existing=True)
        if lock:
            return (await self.execute(stmt.with_for_update())).scalar_one_or_none()
        return (await self.read_from_primary(stmt)).scalar_one_or_none()

    async def history_snapshot(self, conversation_id: int) -> tuple[ImServiceSessionDO, int] | None:
        # 读已提交下也要让归属、版本和整页上界来自同一条主库查询。
        stmt = (
            select(ImServiceSessionDO, ImConversationDO.last_seq)
            .join(ImConversationDO, ImConversationDO.id == ImServiceSessionDO.conversation_id)
            .where(ImServiceSessionDO.conversation_id == conversation_id)
            .execution_options(populate_existing=True)
        )
        return (await self.read_from_primary(stmt)).tuples().one_or_none()

    @staticmethod
    def queue():
        return (
            select(ImServiceSessionDO)
            .where(ImServiceSessionDO.state == "waiting")
            .order_by(ImServiceSessionDO.queue_no)
        )

    async def head(self, *, lock: bool = False) -> ImServiceSessionDO | None:
        stmt = self.queue().limit(1).execution_options(populate_existing=True)
        if lock:
            return (await self.execute(stmt.with_for_update())).scalar_one_or_none()
        return (await self.read_from_primary(stmt)).scalar_one_or_none()

    async def loads(self) -> dict[int, int]:
        agent = ImServiceSessionDO.current_agent_id
        stmt = (
            select(agent, func.count()).where(ImServiceSessionDO.state == "serving").group_by(agent)
        )
        return dict((await self.read_from_primary(stmt)).all())

    async def locked_loads(self, agent_id: int | None = None) -> Counter[int]:
        # 在配置锁内、席位锁前按会话顺序当前读。自动调度比较所有客服，指定接手只查目标。
        agent = ImServiceSessionDO.current_agent_id
        stmt = select(agent).where(ImServiceSessionDO.state == "serving")
        if agent_id is not None:
            stmt = stmt.where(agent == agent_id)
        stmt = stmt.order_by(ImServiceSessionDO.conversation_id).with_for_update()
        return Counter((await self.execute(stmt)).scalars())

    async def waiting_page(self, query: PageQuery) -> PageResult[ImServiceSessionDO]:
        return await self.paginate_query(self.queue(), query)

    async def open_members(self, after: int) -> list[int]:
        stmt = (
            select(ImServiceSessionDO.member_id)
            .where(ImServiceSessionDO.state != "ended", ImServiceSessionDO.member_id > after)
            .order_by(ImServiceSessionDO.member_id)
            .limit(100)
        )
        return list((await self.read_from_primary(stmt)).scalars())

    async def active(self, agent_id: int, *, lock: bool = False) -> list[ImServiceSessionDO]:
        stmt = (
            select(ImServiceSessionDO)
            .where(
                ImServiceSessionDO.state == "serving",
                ImServiceSessionDO.current_agent_id == agent_id,
            )
            .order_by(ImServiceSessionDO.conversation_id)
            .execution_options(populate_existing=True)
        )
        if lock:
            return list((await self.execute(stmt.with_for_update())).scalars())
        return list((await self.read_from_primary(stmt)).scalars())

    async def reception_marks(self, ids: list[int]) -> dict[int, tuple[int, str]]:
        result = await self.read_from_primary(
            select(ImReceptionDO.id, ImConversationDO.last_seq, ImReceptionDO.start_kind)
            .join(ImConversationDO, ImConversationDO.id == ImReceptionDO.conversation_id)
            .where(ImReceptionDO.id.in_(ids))
        )
        return {uid: (seq, kind) for uid, seq, kind in result}

    async def member_conversations(self, ids: list[int]) -> list[int]:
        result = await self.read_from_primary(
            select(ImServiceSessionDO.conversation_id).where(ImServiceSessionDO.member_id.in_(ids))
        )
        return list(result.scalars())

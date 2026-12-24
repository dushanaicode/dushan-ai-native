from sqlalchemy import literal, select, union_all

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_im.controller.admin.vo import MessageListReqVO
from module_im.dal.dataobject.im_message_do import ImMessageDO
from module_im.dal.dataobject.im_service_event_do import ImServiceEventDO


@mapper()
class ImServiceEventMapper(BaseMapper[ImServiceEventDO]):
    def __init__(self) -> None:
        super().__init__(ImServiceEventDO)

    async def by_key(self, key: str) -> ImServiceEventDO | None:
        result = await self.read_from_primary(
            select(ImServiceEventDO).where(ImServiceEventDO.operation_key == key)
        )
        return result.scalar_one_or_none()

    async def message_version(self, conversation_id: int, seq: int) -> int:
        # 文字与事件共用序号，只有事件推进版本。取该条文字之前最近一次状态变更。
        stmt = (
            select(ImServiceEventDO.version)
            .where(ImServiceEventDO.conversation_id == conversation_id, ImServiceEventDO.seq < seq)
            .order_by(ImServiceEventDO.seq.desc())
            .limit(1)
        )
        return (await self.read_from_primary(stmt)).scalar_one()

    async def last_agent(self, conversation_id: int, before: int) -> str | None:
        stmt = (
            select(ImServiceEventDO.to_name)
            .where(
                ImServiceEventDO.conversation_id == conversation_id,
                ImServiceEventDO.seq < before,
                ImServiceEventDO.to_agent_id.is_not(None),
            )
            .order_by(ImServiceEventDO.seq.desc())
            .limit(1)
        )
        return (await self.read_from_primary(stmt)).scalar_one_or_none()

    async def history_keys(
        self, req: MessageListReqVO, last_seq: int
    ) -> list[tuple[str, int, int]]:
        def keys(model, kind):
            stmt = select(literal(kind).label("kind"), model.id, model.seq).where(
                model.conversation_id == req.conversation_id, model.seq <= last_seq
            )
            if req.after_seq is not None:
                return stmt.where(model.seq > req.after_seq)
            if req.before_seq is not None:
                return stmt.where(model.seq < req.before_seq)
            return stmt

        timeline = union_all(keys(ImMessageDO, "text"), keys(ImServiceEventDO, "system")).subquery()
        order = timeline.c.seq if req.after_seq is not None else timeline.c.seq.desc()
        result = await self.read_from_primary(select(timeline).order_by(order).limit(req.limit))
        rows = list(result.tuples())
        if req.after_seq is None:
            rows.reverse()
        return rows

    async def exists_at(self, conversation_id: int, seq: int) -> bool:
        # 投影只验证水位，绝不查询正文。
        for model in (ImServiceEventDO, ImMessageDO):
            stmt = select(model.id).where(
                model.conversation_id == conversation_id, model.seq == seq
            )
            if (await self.read_from_primary(stmt)).scalar_one_or_none() is not None:
                return True
        return False

    async def at_version(
        self, conversation_id: int, version: int, *, lock: bool = False
    ) -> ImServiceEventDO:
        stmt = select(ImServiceEventDO).where(
            ImServiceEventDO.conversation_id == conversation_id,
            ImServiceEventDO.version == version,
        )
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
            return (await self.execute(stmt)).scalar_one()
        return (await self.read_from_primary(stmt)).scalar_one()

from datetime import datetime

from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_im.dal.dataobject.im_agent_state_do import ImAgentStateDO


@mapper()
class ImAgentStateMapper(BaseMapper[ImAgentStateDO]):
    def __init__(self) -> None:
        super().__init__(ImAgentStateDO)

    async def find(self, agent_id: int, *, lock: bool = False) -> ImAgentStateDO | None:
        stmt = (
            select(ImAgentStateDO)
            .where(ImAgentStateDO.agent_id == agent_id)
            .execution_options(populate_existing=True)
        )
        if lock:
            return (await self.execute(stmt.with_for_update())).scalar_one_or_none()
        return (await self.read_from_primary(stmt)).scalar_one_or_none()

    async def accepting(
        self, after_id: int, limit: int, *, expired_at: datetime | None = None
    ) -> list[ImAgentStateDO]:
        stmt = (
            select(ImAgentStateDO)
            .where(ImAgentStateDO.accepting.is_(True), ImAgentStateDO.agent_id > after_id)
            .order_by(ImAgentStateDO.agent_id)
            .limit(limit)
        )
        if expired_at is not None:
            stmt = stmt.where(ImAgentStateDO.lease_until <= expired_at)
        return list((await self.read_from_primary(stmt)).scalars())

    async def online(self, *, lock: bool = False) -> list[ImAgentStateDO]:
        stmt = (
            select(ImAgentStateDO)
            .where(ImAgentStateDO.accepting.is_(True))
            .order_by(ImAgentStateDO.agent_id)
            .execution_options(populate_existing=True)
        )
        if lock:
            return list((await self.execute(stmt.with_for_update())).scalars())
        return list((await self.read_from_primary(stmt)).scalars())

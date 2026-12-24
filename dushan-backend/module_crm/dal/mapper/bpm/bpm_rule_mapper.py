from __future__ import annotations

from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_crm.dal.dataobject.bpm.bpm_rule_do import BpmRuleDO


@mapper()
class BpmRuleMapper(BaseMapper[BpmRuleDO]):
    def __init__(self) -> None:
        super().__init__(BpmRuleDO)

    async def load(self, biz_type: str, *, lock: bool) -> list[BpmRuleDO]:
        query = (
            select(BpmRuleDO)
            .where(BpmRuleDO.biz_type == biz_type)
            .execution_options(populate_existing=True)
        )
        if lock:
            result = await self.execute(query.with_for_update())
        else:
            result = await self.read_from_primary(query)
        return list(result.scalars())

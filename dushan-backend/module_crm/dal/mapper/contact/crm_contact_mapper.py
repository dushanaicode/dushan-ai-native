from __future__ import annotations

from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_crm.dal.dataobject.contact.crm_contact_do import CrmContactDO


@mapper()
class CrmContactMapper(BaseMapper[CrmContactDO]):
    def __init__(self) -> None:
        super().__init__(CrmContactDO)

    async def select_for_customer(self, customer_id: int) -> list[CrmContactDO]:
        result = await self.read(
            select(CrmContactDO)
            .where(CrmContactDO.customer_id == customer_id)
            .order_by(CrmContactDO.id)
        )
        return list(result.scalars())

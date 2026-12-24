from __future__ import annotations

from datetime import datetime

from sqlalchemy import Select, select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_crm.controller.admin.receivable.vo.crm_receivable_page_req_vo import (
    CrmReceivablePageReqVO,
)
from module_crm.dal.dataobject.receivable.crm_receivable_do import CrmReceivableDO


@mapper()
class CrmReceivableMapper(BaseMapper[CrmReceivableDO]):
    def __init__(self) -> None:
        super().__init__(CrmReceivableDO)

    async def select_by_entry(self, entry_no: str) -> CrmReceivableDO | None:
        result = await self.read_from_primary(
            select(CrmReceivableDO).where(CrmReceivableDO.entry_no == entry_no)
        )
        return result.scalar_one_or_none()

    async def select_page(
        self, query: CrmReceivablePageReqVO, customers: Select
    ) -> PageResult[CrmReceivableDO]:
        stmt = select(CrmReceivableDO).where(CrmReceivableDO.customer_id.in_(customers))
        if query.customer_id is not None:
            stmt = stmt.where(CrmReceivableDO.customer_id == query.customer_id)
        if query.entry_no is not None:
            stmt = stmt.where(CrmReceivableDO.entry_no == query.entry_no)
        if query.state is not None:
            stmt = stmt.where(CrmReceivableDO.state == query.state)
        return await self.paginate_query(
            stmt.order_by(CrmReceivableDO.due_date, CrmReceivableDO.id), query
        )

    async def lock(self, item_id: int) -> CrmReceivableDO | None:
        if not self.session_provider.in_transaction():
            raise RuntimeError("crm.receivable.transaction_required")
        result = await self.execute(
            select(CrmReceivableDO)
            .where(CrmReceivableDO.id == item_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def close_open(self, item_id: int, state: str, closed_at: datetime) -> int:
        return await self.update_by_condition(
            {"state": state, "closed_at": closed_at},
            CrmReceivableDO.id == item_id,
            CrmReceivableDO.state == "OPEN",
            CrmReceivableDO.closed_at.is_(None),
        )

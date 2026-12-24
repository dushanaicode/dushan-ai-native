from __future__ import annotations

from datetime import date

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_crm.controller.admin.customer.vo.crm_customer_page_req_vo import CrmCustomerPageReqVO
from module_crm.dal.dataobject.customer.crm_customer_do import CrmCustomerDO


@mapper()
class CrmCustomerMapper(BaseMapper[CrmCustomerDO]):
    def __init__(self) -> None:
        super().__init__(CrmCustomerDO)

    async def lock(self, customer_id: int) -> CrmCustomerDO | None:
        result = await self.execute(
            select(CrmCustomerDO)
            .where(CrmCustomerDO.id == customer_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def select_page(
        self, query: CrmCustomerPageReqVO, today: date
    ) -> PageResult[CrmCustomerDO]:
        stmt = select(CrmCustomerDO)
        if query.name is not None:
            stmt = stmt.where(CrmCustomerDO.name.icontains(query.name, autoescape=True, escape="!"))
        if query.stage is not None:
            stmt = stmt.where(CrmCustomerDO.stage == query.stage)
        if query.due is None:
            stmt = stmt.order_by(CrmCustomerDO.id.desc())
        else:
            scheduled = CrmCustomerDO.next_follow_date
            condition = {
                "pending": scheduled <= today,
                "overdue": scheduled < today,
                "today": scheduled == today,
                "future": scheduled > today,
            }[query.due]
            stmt = stmt.where(condition).order_by(scheduled, CrmCustomerDO.id)
        return await self.paginate_query(stmt, query)

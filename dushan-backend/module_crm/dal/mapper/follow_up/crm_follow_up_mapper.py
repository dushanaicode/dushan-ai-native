from __future__ import annotations

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_crm.controller.admin.follow_up.vo.crm_follow_up_page_req_vo import CrmFollowUpPageReqVO
from module_crm.dal.dataobject.follow_up.crm_follow_up_do import CrmFollowUpDO


@mapper()
class CrmFollowUpMapper(BaseMapper[CrmFollowUpDO]):
    def __init__(self) -> None:
        super().__init__(CrmFollowUpDO)

    async def select_page(self, query: CrmFollowUpPageReqVO) -> PageResult[CrmFollowUpDO]:
        stmt = (
            select(CrmFollowUpDO)
            .where(CrmFollowUpDO.customer_id == query.customer_id)
            .order_by(CrmFollowUpDO.create_time.desc(), CrmFollowUpDO.id.desc())
        )
        return await self.paginate_query(stmt, query)

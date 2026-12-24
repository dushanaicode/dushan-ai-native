from __future__ import annotations

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_crm.controller.admin.bpm.vo.bpm_vo import ApprovalPageReqVO
from module_crm.dal.dataobject.bpm.bpm_cc_do import BpmCcDO as Cc
from module_crm.dal.dataobject.bpm.bpm_instance_do import BpmInstanceDO as Instance


@mapper()
class BpmCcMapper(BaseMapper[Cc]):
    def __init__(self) -> None:
        super().__init__(Cc)

    async def mine(self, biz: str, uid: int, req: ApprovalPageReqVO) -> PageResult[Cc]:
        stmt = (
            select(Cc)
            .join(Instance, Cc.instance_id == Instance.id)
            .where(
                Instance.biz_type == biz,
                Instance.deleted.is_(False),
                Instance.status == "APPROVED",
                Cc.user_id == uid,
            )
        )
        if req.entry_no is not None:
            stmt = stmt.where(Instance.entry_no == req.entry_no)
        return await self.paginate_query(stmt.order_by(Cc.create_time.desc(), Cc.id.desc()), req)

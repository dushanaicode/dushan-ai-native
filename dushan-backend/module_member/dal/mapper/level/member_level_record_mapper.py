from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.controller.admin.level.vo.record.member_level_record_page_req_vo import (
    MemberLevelRecordPageReqVO,
)
from module_member.dal.dataobject.level.member_level_record_do import MemberLevelRecordDO


@mapper()
class MemberLevelRecordMapper(BaseMapper[MemberLevelRecordDO]):
    """会员等级记录数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberLevelRecordDO)

    async def select_page(
        self, req_vo: MemberLevelRecordPageReqVO, user_ids: Collection[int] | None = None
    ) -> PageResult[MemberLevelRecordDO]:
        """按条件分页查询会员等级变更记录。"""
        stmt = select(MemberLevelRecordDO)
        if user_ids is not None:
            stmt = stmt.where(MemberLevelRecordDO.user_id.in_(user_ids))
        if req_vo.user_id is not None:
            stmt = stmt.where(MemberLevelRecordDO.user_id == req_vo.user_id)
        if req_vo.level_id is not None:
            stmt = stmt.where(MemberLevelRecordDO.level_id == req_vo.level_id)
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(MemberLevelRecordDO.create_time.between(start_time, end_time))
        stmt = stmt.order_by(MemberLevelRecordDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

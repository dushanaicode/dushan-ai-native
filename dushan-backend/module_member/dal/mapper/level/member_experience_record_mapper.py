from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import select

from framework.common.page import PageQuery, PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.controller.admin.level.vo.experience.member_experience_record_page_req_vo import (
    MemberExperienceRecordPageReqVO,
)
from module_member.dal.dataobject.level.member_experience_record_do import MemberExperienceRecordDO


@mapper()
class MemberExperienceRecordMapper(BaseMapper[MemberExperienceRecordDO]):
    """会员经验记录数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberExperienceRecordDO)

    async def select_page(
        self, req_vo: MemberExperienceRecordPageReqVO, user_ids: Collection[int] | None = None
    ) -> PageResult[MemberExperienceRecordDO]:
        """后台按条件分页查询会员经验记录。"""
        stmt = select(MemberExperienceRecordDO)
        if user_ids is not None:
            stmt = stmt.where(MemberExperienceRecordDO.user_id.in_(user_ids))
        if req_vo.user_id is not None:
            stmt = stmt.where(MemberExperienceRecordDO.user_id == req_vo.user_id)
        if req_vo.biz_id:
            stmt = stmt.where(MemberExperienceRecordDO.biz_id == req_vo.biz_id)
        if req_vo.biz_type is not None:
            stmt = stmt.where(MemberExperienceRecordDO.biz_type == req_vo.biz_type)
        if req_vo.title:
            stmt = stmt.where(
                MemberExperienceRecordDO.title.icontains(req_vo.title, autoescape=True, escape="\\")
            )
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(MemberExperienceRecordDO.create_time.between(start_time, end_time))
        stmt = stmt.order_by(MemberExperienceRecordDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    async def select_by_biz_key(
        self, user_id: int, biz_type: int, biz_id: str
    ) -> MemberExperienceRecordDO | None:
        """按幂等业务键从主库查询是否已存在会员经验记录。"""
        result = await self.read_from_primary(
            select(MemberExperienceRecordDO).where(
                MemberExperienceRecordDO.user_id == user_id,
                MemberExperienceRecordDO.biz_type == biz_type,
                MemberExperienceRecordDO.biz_id == biz_id,
            )
        )
        return result.scalar_one_or_none()

    async def select_page_by_user_id(
        self, user_id: int, page_query: PageQuery
    ) -> PageResult[MemberExperienceRecordDO]:
        """App 端分页查询指定会员本人的经验记录。"""
        stmt = (
            select(MemberExperienceRecordDO)
            .where(MemberExperienceRecordDO.user_id == user_id)
            .order_by(MemberExperienceRecordDO.id.desc())
        )
        return await self.paginate_query(stmt, page_query)

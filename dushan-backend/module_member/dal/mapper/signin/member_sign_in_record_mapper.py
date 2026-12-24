from __future__ import annotations

from collections.abc import Collection
from datetime import date

from sqlalchemy import select

from framework.common.page import PageQuery, PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.controller.admin.signin.vo.record.member_sign_in_record_page_req_vo import (
    MemberSignInRecordPageReqVO,
)
from module_member.dal.dataobject.signin.member_sign_in_record_do import MemberSignInRecordDO


@mapper()
class MemberSignInRecordMapper(BaseMapper[MemberSignInRecordDO]):
    """会员签到记录数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberSignInRecordDO)

    async def select_page_by_admin(
        self, req_vo: MemberSignInRecordPageReqVO, user_ids: Collection[int] | None = None
    ) -> PageResult[MemberSignInRecordDO]:
        """后台按条件分页查询会员签到记录。"""
        stmt = select(MemberSignInRecordDO)
        if user_ids is not None:
            stmt = stmt.where(MemberSignInRecordDO.user_id.in_(user_ids))
        if req_vo.user_id is not None:
            stmt = stmt.where(MemberSignInRecordDO.user_id == req_vo.user_id)
        if req_vo.day is not None:
            stmt = stmt.where(MemberSignInRecordDO.day == req_vo.day)
        if req_vo.sign_date is not None:
            start_date, end_date = req_vo.sign_date
            stmt = stmt.where(MemberSignInRecordDO.sign_date.between(start_date, end_date))
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(MemberSignInRecordDO.create_time.between(start_time, end_time))
        stmt = stmt.order_by(MemberSignInRecordDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    async def select_page_by_user_id(
        self, user_id: int, page_query: PageQuery
    ) -> PageResult[MemberSignInRecordDO]:
        """App 端分页查询指定会员本人的签到记录。"""
        stmt = (
            select(MemberSignInRecordDO)
            .where(MemberSignInRecordDO.user_id == user_id)
            .order_by(MemberSignInRecordDO.id.desc())
        )
        return await self.paginate_query(stmt, page_query)

    async def select_by_user_id_and_sign_date(
        self, user_id: int, sign_date: date
    ) -> MemberSignInRecordDO | None:
        """按会员编号与签到日历日查询当天签到记录。"""
        result = await self.read_from_primary(
            select(MemberSignInRecordDO).where(
                MemberSignInRecordDO.user_id == user_id,
                MemberSignInRecordDO.sign_date == sign_date,
            )
        )
        return result.scalar_one_or_none()

    async def select_count_by_user_id(self, user_id: int) -> int:
        """统计指定会员累计签到天数。"""
        return await self.count(MemberSignInRecordDO.user_id == user_id)

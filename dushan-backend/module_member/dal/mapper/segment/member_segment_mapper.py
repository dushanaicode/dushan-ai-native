from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from framework.common.enums import StatusEnum
from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.controller.admin.segment.vo.member_segment_page_req_vo import (
    MemberSegmentPageReqVO,
)
from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO


@mapper()
class MemberSegmentMapper(BaseMapper[MemberSegmentDO]):
    """会员动态分群数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberSegmentDO)

    async def select_by_id_for_update(self, segment_id: int) -> MemberSegmentDO | None:
        """在事务内按主键行锁读取有效动态分群。"""
        result = await self.execute(
            select(MemberSegmentDO)
            .where(MemberSegmentDO.id == segment_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def select_by_name(self, name: str) -> MemberSegmentDO | None:
        """从主库按分群名称查询有效记录。"""
        result = await self.read_from_primary(
            select(MemberSegmentDO).where(MemberSegmentDO.name == name)
        )
        return result.scalar_one_or_none()

    async def compare_and_update_stats(
        self,
        segment_id: int,
        *,
        expected_version: int,
        user_count: int,
        last_calculate_time: datetime,
    ) -> int:
        """按启用状态与版本号条件回写分群统计，拒绝被新规则、停用或更新计算超越的旧结果。"""
        return await self.update_by_condition(
            {
                "user_count": user_count,
                "last_calculate_time": last_calculate_time,
                "version": expected_version + 1,
            },
            MemberSegmentDO.id == segment_id,
            MemberSegmentDO.status == StatusEnum.ENABLE.code,
            MemberSegmentDO.version == expected_version,
        )

    async def select_list_by_status(self, status: int) -> list[MemberSegmentDO]:
        """按状态查询有效分群列表。"""
        result = await self.read(
            select(MemberSegmentDO)
            .where(MemberSegmentDO.status == status)
            .order_by(MemberSegmentDO.id.asc())
        )
        return list(result.scalars().all())

    async def select_page(self, req_vo: MemberSegmentPageReqVO) -> PageResult[MemberSegmentDO]:
        """按名称、状态与创建时间分页查询分群列表。"""
        stmt = select(MemberSegmentDO)
        if req_vo.name:
            stmt = stmt.where(
                MemberSegmentDO.name.icontains(req_vo.name, autoescape=True, escape="\\")
            )
        if req_vo.status is not None:
            stmt = stmt.where(MemberSegmentDO.status == req_vo.status)
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(MemberSegmentDO.create_time.between(start_time, end_time))
        stmt = stmt.order_by(MemberSegmentDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

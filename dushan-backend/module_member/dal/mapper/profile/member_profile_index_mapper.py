from __future__ import annotations

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.controller.admin.profile.vo.member_profile_index_page_req_vo import (
    MemberProfileIndexPageReqVO,
)
from module_member.dal.dataobject.profile.member_profile_index_do import MemberProfileIndexDO


@mapper()
class MemberProfileIndexMapper(BaseMapper[MemberProfileIndexDO]):
    """会员画像指标数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberProfileIndexDO)

    async def select_by_id_for_update(self, profile_index_id: int) -> MemberProfileIndexDO | None:
        """在事务内按主键行锁读取有效画像指标。"""
        result = await self.execute(
            select(MemberProfileIndexDO)
            .where(MemberProfileIndexDO.id == profile_index_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def select_by_code(self, code: str) -> MemberProfileIndexDO | None:
        """从主库按指标编码查询有效记录。"""
        result = await self.read_from_primary(
            select(MemberProfileIndexDO).where(MemberProfileIndexDO.code == code)
        )
        return result.scalar_one_or_none()

    async def select_all_ordered(self) -> list[MemberProfileIndexDO]:
        """按编号升序返回全部有效画像指标。"""
        result = await self.read(
            select(MemberProfileIndexDO).order_by(MemberProfileIndexDO.id.asc())
        )
        return list(result.scalars().all())

    async def select_page(
        self, req_vo: MemberProfileIndexPageReqVO
    ) -> PageResult[MemberProfileIndexDO]:
        """按编码、名称、分类、数据类型、状态与创建时间分页查询。"""
        stmt = select(MemberProfileIndexDO)
        if req_vo.code:
            stmt = stmt.where(
                MemberProfileIndexDO.code.icontains(req_vo.code, autoescape=True, escape="\\")
            )
        if req_vo.name:
            stmt = stmt.where(
                MemberProfileIndexDO.name.icontains(req_vo.name, autoescape=True, escape="\\")
            )
        if req_vo.category:
            stmt = stmt.where(MemberProfileIndexDO.category == req_vo.category)
        if req_vo.data_type:
            stmt = stmt.where(MemberProfileIndexDO.data_type == req_vo.data_type)
        if req_vo.status is not None:
            stmt = stmt.where(MemberProfileIndexDO.status == req_vo.status)
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(MemberProfileIndexDO.create_time.between(start_time, end_time))
        stmt = stmt.order_by(MemberProfileIndexDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

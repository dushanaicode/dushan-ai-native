from __future__ import annotations

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.controller.admin.group.vo.member_group_page_req_vo import MemberGroupPageReqVO
from module_member.dal.dataobject.group.member_group_do import MemberGroupDO


@mapper()
class MemberGroupMapper(BaseMapper[MemberGroupDO]):
    """会员分组数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberGroupDO)

    async def select_by_id_for_update(self, group_id: int) -> MemberGroupDO | None:
        """在事务内按主键行锁读取有效会员分组。"""
        result = await self.execute(
            select(MemberGroupDO)
            .where(MemberGroupDO.id == group_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def select_by_name(self, name: str) -> MemberGroupDO | None:
        """按分组名称查询有效分组。"""
        result = await self.read_from_primary(
            select(MemberGroupDO).where(MemberGroupDO.name == name)
        )
        return result.scalar_one_or_none()

    async def select_list_by_status(self, status: int) -> list[MemberGroupDO]:
        """按状态查询分组列表。"""
        result = await self.read(
            select(MemberGroupDO)
            .where(MemberGroupDO.status == status)
            .order_by(MemberGroupDO.id.asc())
        )
        return list(result.scalars().all())

    async def select_page(self, req_vo: MemberGroupPageReqVO) -> PageResult[MemberGroupDO]:
        """按可选条件分页查询会员分组。"""
        stmt = select(MemberGroupDO)
        if req_vo.name:
            stmt = stmt.where(
                MemberGroupDO.name.icontains(req_vo.name, autoescape=True, escape="\\")
            )
        if req_vo.status is not None:
            stmt = stmt.where(MemberGroupDO.status == req_vo.status)
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(MemberGroupDO.create_time.between(start_time, end_time))
        stmt = stmt.order_by(MemberGroupDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

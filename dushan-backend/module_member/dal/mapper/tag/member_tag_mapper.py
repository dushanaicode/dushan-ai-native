from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.controller.admin.tag.vo.member_tag_page_req_vo import MemberTagPageReqVO
from module_member.dal.dataobject.tag.member_tag_do import MemberTagDO


@mapper()
class MemberTagMapper(BaseMapper[MemberTagDO]):
    """会员标签数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberTagDO)

    async def select_by_id_for_update(self, tag_id: int) -> MemberTagDO | None:
        """在事务内行锁查询有效标签记录。"""
        result = await self.execute(
            select(MemberTagDO)
            .where(MemberTagDO.id == tag_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def select_by_ids_for_update(self, ids: Collection[int]) -> list[MemberTagDO]:
        """在事务内按主键升序批量行锁查询有效标签，防并发删除竞态。"""
        ordered_ids = sorted(set(ids))
        if not ordered_ids:
            return []
        result = await self.execute(
            select(MemberTagDO)
            .where(MemberTagDO.id.in_(ordered_ids))
            .order_by(MemberTagDO.id.asc())
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return list(result.scalars().all())

    async def select_by_name(self, name: str) -> MemberTagDO | None:
        """按标签名称查询有效标签。"""
        result = await self.read_from_primary(select(MemberTagDO).where(MemberTagDO.name == name))
        return result.scalar_one_or_none()

    async def select_all_list(self) -> list[MemberTagDO]:
        """查询全部有效标签。"""
        result = await self.read(select(MemberTagDO).order_by(MemberTagDO.id.asc()))
        return list(result.scalars().all())

    async def select_page(self, req_vo: MemberTagPageReqVO) -> PageResult[MemberTagDO]:
        """按可选条件分页查询会员标签。"""
        stmt = select(MemberTagDO)
        if req_vo.name:
            stmt = stmt.where(MemberTagDO.name.icontains(req_vo.name, autoescape=True, escape="\\"))
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(MemberTagDO.create_time.between(start_time, end_time))
        stmt = stmt.order_by(MemberTagDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

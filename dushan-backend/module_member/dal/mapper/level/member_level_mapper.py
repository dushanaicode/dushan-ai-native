from __future__ import annotations

from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.controller.admin.level.vo.level.member_level_list_req_vo import (
    MemberLevelListReqVO,
)
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO


@mapper()
class MemberLevelMapper(BaseMapper[MemberLevelDO]):
    """会员等级数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberLevelDO)

    async def select_by_id_for_update(self, level_id: int) -> MemberLevelDO | None:
        """在事务内按主键行锁读取有效会员等级。"""
        result = await self.execute(
            select(MemberLevelDO)
            .where(MemberLevelDO.id == level_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def select_all_for_update(self) -> list[MemberLevelDO]:
        """在事务内按主键升序直接行锁当前读全部有效会员等级，避免旧快照读与死锁。"""
        result = await self.execute(
            select(MemberLevelDO)
            .order_by(MemberLevelDO.id.asc())
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return list(result.scalars().all())

    async def select_by_name(self, name: str) -> MemberLevelDO | None:
        """从主库按名称查询有效会员等级。"""
        result = await self.read_from_primary(
            select(MemberLevelDO).where(MemberLevelDO.name == name)
        )
        return result.scalar_one_or_none()

    async def select_by_level(self, level: int) -> MemberLevelDO | None:
        """从主库按等级序号查询有效会员等级。"""
        result = await self.read_from_primary(
            select(MemberLevelDO).where(MemberLevelDO.level == level)
        )
        return result.scalar_one_or_none()

    async def select_list_by_vo(self, req_vo: MemberLevelListReqVO) -> list[MemberLevelDO]:
        """按可选名称和状态查询会员等级列表，按等级序号升序返回。"""
        stmt = select(MemberLevelDO)
        if req_vo.name:
            stmt = stmt.where(
                MemberLevelDO.name.icontains(req_vo.name, autoescape=True, escape="\\")
            )
        if req_vo.status is not None:
            stmt = stmt.where(MemberLevelDO.status == req_vo.status)
        stmt = stmt.order_by(MemberLevelDO.level.asc(), MemberLevelDO.id.asc())
        result = await self.read(stmt)
        return list(result.scalars().all())

    async def select_list_by_status(self, status: int) -> list[MemberLevelDO]:
        """查询指定状态的会员等级列表，按等级序号升序返回。"""
        stmt = (
            select(MemberLevelDO)
            .where(MemberLevelDO.status == status)
            .order_by(MemberLevelDO.level.asc(), MemberLevelDO.id.asc())
        )
        result = await self.read(stmt)
        return list(result.scalars().all())

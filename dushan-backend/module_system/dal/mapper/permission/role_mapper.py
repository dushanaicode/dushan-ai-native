from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import select

from framework.common.page import PageResult
from framework.common.utils import StrUtils
from framework.starter_database.public import (
    BaseMapper,
)
from framework.starter_di.public import (
    mapper,
)
from module_system.controller.admin.permission.vo.role.role_page_req_vo import RolePageReqVO
from module_system.dal.dataobject.permission.role_do import RoleDO


@mapper()
class RoleMapper(BaseMapper[RoleDO]):
    def __init__(self):
        super().__init__(RoleDO)

    async def select_page(self, req_vo: RolePageReqVO) -> PageResult[RoleDO]:
        stmt = select(RoleDO)
        if req_vo.name:
            escaped = StrUtils.escape_like(req_vo.name)
            stmt = stmt.where(RoleDO.name.ilike(f"%{escaped}%", escape="\\"))
        if req_vo.code:
            escaped_code = StrUtils.escape_like(req_vo.code)
            stmt = stmt.where(RoleDO.code.ilike(f"%{escaped_code}%", escape="\\"))
        if req_vo.status is not None:
            stmt = stmt.where(RoleDO.status == req_vo.status)
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(RoleDO.create_time.between(start_time, end_time))
        stmt = stmt.order_by(RoleDO.sort.asc())
        return await self.paginate_query(stmt, req_vo)

    async def select_by_name(self, name: str) -> RoleDO | None:
        stmt = select(RoleDO).where(RoleDO.name == name)
        result = await self.read(stmt)
        return result.scalar_one_or_none()

    async def select_by_code(self, code: str) -> RoleDO | None:
        stmt = select(RoleDO).where(RoleDO.code == code)
        result = await self.read(stmt)
        return result.scalar_one_or_none()

    async def select_list_by_status(self, statuses: Collection[int]) -> list[RoleDO]:
        stmt = select(RoleDO)
        if statuses:
            stmt = stmt.where(RoleDO.status.in_(statuses))
        result = await self.read(stmt)
        return list(result.scalars().all())

    async def select_batch_ids(self, ids: Collection[int]) -> list[RoleDO]:
        stmt = select(RoleDO).where(RoleDO.id.in_(ids))
        result = await self.read(stmt)
        return list(result.scalars().all())

    async def select_by_id_from_primary(self, role_id: int) -> RoleDO | None:
        stmt = select(RoleDO).where(RoleDO.id == role_id)
        result = await self.read_from_primary(stmt)
        return result.scalar_one_or_none()

    async def select_by_id_for_update(self, role_id: int) -> RoleDO | None:
        stmt = select(RoleDO).where(RoleDO.id == role_id).with_for_update()
        result = await self.execute(stmt)
        return result.scalar_one_or_none()

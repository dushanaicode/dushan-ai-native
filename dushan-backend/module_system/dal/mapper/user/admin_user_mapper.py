from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import func, or_, select

from framework.common.enums import StatusEnum
from framework.common.page import PageResult
from framework.common.utils import StrUtils
from framework.starter_database.public import (
    AuthenticationReader,
    BaseMapper,
)
from framework.starter_di.public import (
    mapper,
)
from module_system.controller.admin.user.vo.user.user_page_req_vo import UserPageReqVO
from module_system.controller.admin.user.vo.user.user_simple_page_req_vo import (
    UserSimplePageReqVO,
)
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.dal.mapper.auth.system_authentication_mapper import SystemAuthenticationMapper


@mapper()
class AdminUserMapper(BaseMapper[AdminUserDO]):
    def __init__(self):
        super().__init__(AdminUserDO)

    async def select_by_username(self, username: str) -> AdminUserDO | None:
        normalized = SystemAuthenticationMapper.normalize_username(username)
        stmt = select(AdminUserDO).where(func.lower(AdminUserDO.username) == normalized)
        result = await self.read(stmt)
        return result.scalar_one_or_none()

    async def select_by_email(self, email: str) -> AdminUserDO | None:
        normalized = SystemAuthenticationMapper.normalize_email(email)
        stmt = select(AdminUserDO).where(func.lower(AdminUserDO.email) == normalized)
        result = await self.read(stmt)
        return result.scalar_one_or_none()

    async def select_by_mobile(self, mobile: str) -> AdminUserDO | None:
        stmt = select(AdminUserDO).where(AdminUserDO.mobile == mobile)
        result = await self.read(stmt)
        return result.scalar_one_or_none()

    async def select_page(
        self,
        req_vo: UserPageReqVO,
        dept_ids: Collection[int] | None,
        user_ids: Collection[int] | None,
    ) -> PageResult[AdminUserDO]:
        stmt = select(AdminUserDO)
        if req_vo.username:
            escaped = StrUtils.escape_like(req_vo.username)
            stmt = stmt.where(AdminUserDO.username.ilike(f"%{escaped}%", escape="\\"))
        if req_vo.mobile:
            escaped_m = StrUtils.escape_like(req_vo.mobile)
            stmt = stmt.where(AdminUserDO.mobile.ilike(f"%{escaped_m}%", escape="\\"))
        if req_vo.status is not None:
            stmt = stmt.where(AdminUserDO.status == req_vo.status)
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(AdminUserDO.create_time.between(start_time, end_time))
        if dept_ids:
            stmt = stmt.where(AdminUserDO.dept_id.in_(dept_ids))
        if user_ids is not None:
            if not user_ids:
                return PageResult.empty()
            stmt = stmt.where(AdminUserDO.id.in_(user_ids))
        stmt = stmt.order_by(AdminUserDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    async def select_simple_page(
        self,
        req_vo: UserSimplePageReqVO,
        dept_ids: Collection[int] | None,
    ) -> PageResult[AdminUserDO]:
        """按启用状态、部门与关键词分页查询当前可见员工精简列表。"""
        stmt = select(AdminUserDO).where(AdminUserDO.status == StatusEnum.ENABLE.code)
        if dept_ids:
            stmt = stmt.where(AdminUserDO.dept_id.in_(dept_ids))
        if req_vo.keyword:
            keyword = req_vo.keyword.strip()
            if keyword:
                escaped = StrUtils.escape_like(keyword)
                pattern = f"%{escaped}%"
                stmt = stmt.where(
                    or_(
                        AdminUserDO.username.ilike(pattern, escape="\\"),
                        AdminUserDO.nickname.ilike(pattern, escape="\\"),
                    )
                )
        stmt = stmt.order_by(AdminUserDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    async def exists_any_user_with_post_ids(self, post_ids: Collection[int]) -> bool:
        """按全局主库检查是否存在有效用户在其岗位列表中引用任一目标岗位。"""
        target_ids = set(post_ids)
        if not target_ids:
            return False
        reader = AuthenticationReader(self.session_provider, (AdminUserDO,))
        rows = await reader.read(
            select(AdminUserDO.__table__.c.post_ids).where(
                AdminUserDO.__table__.c.post_ids.is_not(None)
            )
        )
        for row in rows:
            assigned = row["post_ids"]
            if assigned is None:
                continue
            if not isinstance(assigned, list):
                raise ValueError(f"用户岗位列表格式无效：{type(assigned).__name__}")
            for item in assigned:
                if type(item) is int:
                    post_id = item
                elif isinstance(item, str) and item.isdigit():
                    post_id = int(item)
                else:
                    raise ValueError(f"用户岗位编号格式无效：{item!r}")
                if post_id in target_ids:
                    return True
        return False

    async def select_list_by_nickname(self, nickname: str) -> list[AdminUserDO]:
        escaped = StrUtils.escape_like(nickname)
        stmt = select(AdminUserDO).where(
            AdminUserDO.nickname.ilike("%" + escaped + "%", escape="\\")
        )
        result = await self.read(stmt)
        return list(result.scalars().all())

    async def select_by_keyword(self, keyword: str, limit: int = 20) -> list[AdminUserDO]:
        """按昵称或手机号模糊搜索"""
        escaped = StrUtils.escape_like(keyword)
        pattern = f"%{escaped}%"
        stmt = (
            select(AdminUserDO)
            .where(
                or_(
                    AdminUserDO.nickname.ilike(pattern, escape="\\"),
                    AdminUserDO.mobile.ilike(pattern, escape="\\"),
                )
            )
            .limit(limit)
        )
        result = await self.read(stmt)
        return list(result.scalars().all())

    async def select_list_by_status(self, status: int) -> list[AdminUserDO]:
        stmt = select(AdminUserDO).where(AdminUserDO.status == status)
        result = await self.read(stmt)
        return list(result.scalars().all())

    async def select_list_by_dept_ids(self, dept_ids: Collection[int]) -> list[AdminUserDO]:
        stmt = select(AdminUserDO).where(AdminUserDO.dept_id.in_(dept_ids))
        result = await self.read(stmt)
        return list(result.scalars().all())

    async def select_count_by_dept_id(self, dept_id: int) -> int:
        stmt = (
            select(func.count(AdminUserDO.id))
            .select_from(AdminUserDO)
            .where(AdminUserDO.dept_id == dept_id)
        )
        result = await self.read(stmt)
        return int(result.scalar_one())

    async def select_count(self) -> int:
        stmt = select(func.count(AdminUserDO.id)).select_from(AdminUserDO)
        result = await self.read(stmt)
        return int(result.scalar_one())

    async def select_batch_ids(self, id_list: Collection[int]) -> list[AdminUserDO]:
        return await self.select_by_ids(id_list)

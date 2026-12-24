from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from sqlalchemy import or_, select

from framework.common.enums import StatusEnum
from framework.common.page import PageResult
from framework.common.utils import ValidationUtils
from framework.starter_database.public import BaseMapper, JsonArrayContains
from framework.starter_di.public import mapper
from module_member.controller.admin.user.vo.member_user_page_req_vo import MemberUserPageReqVO
from module_member.controller.admin.user.vo.member_user_simple_page_req_vo import (
    MemberUserSimplePageReqVO,
)
from module_member.dal.dataobject.user.member_user_do import MemberUserDO


@mapper()
class MemberUserMapper(BaseMapper[MemberUserDO]):
    """会员用户数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberUserDO)

    async def select_by_mobile(self, mobile: str) -> MemberUserDO | None:
        """按手机号查询有效会员。"""
        result = await self.read_from_primary(
            select(MemberUserDO).where(MemberUserDO.mobile == mobile)
        )
        return result.scalar_one_or_none()

    async def select_retention_due_ids(
        self, cutoff: datetime, after_id: int, batch_size: int
    ) -> list[int]:
        """按主键翻页，只选已注销且已过保留期的会员。"""
        stmt = (
            select(MemberUserDO.id)
            .where(
                MemberUserDO.deleted.is_(True),
                MemberUserDO.deletion_completed_at < cutoff,
                MemberUserDO.id > after_id,
            )
            .order_by(MemberUserDO.id)
            .limit(batch_size)
        )
        with self.session_provider.options(include_deleted=True):
            result = await self.read_from_primary(stmt)
        return list(result.scalars())

    async def select_due_deletion_ids(self, cutoff: datetime) -> list[int]:
        """只读候选编号，执行时逐个加锁复核申请时间。"""
        result = await self.read_from_primary(
            select(MemberUserDO.id).where(MemberUserDO.deletion_requested_at <= cutoff)
        )
        return list(result.scalars())

    async def select_by_email(self, email: str) -> MemberUserDO | None:
        """按邮箱查询有效会员。"""
        result = await self.read_from_primary(
            select(MemberUserDO).where(MemberUserDO.email == email)
        )
        return result.scalar_one_or_none()

    async def select_by_id_for_update(self, user_id: int) -> MemberUserDO | None:
        """在事务内行锁查询会员记录，用于并发安全的凭据与状态变更。"""
        result = await self.execute(
            select(MemberUserDO)
            .where(MemberUserDO.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def select_by_mobile_for_update(self, mobile: str) -> MemberUserDO | None:
        """在事务内按手机号行锁查询当前有效会员，用于找回密码与归属核验。"""
        result = await self.execute(
            select(MemberUserDO)
            .where(MemberUserDO.mobile == mobile)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def select_by_ids_for_update(self, ids: Collection[int]) -> list[MemberUserDO]:
        """在事务内按主键升序批量行锁查询有效会员，避免并发批量写入死锁。"""
        ordered_ids = sorted(set(ids))
        if not ordered_ids:
            return []
        result = await self.execute(
            select(MemberUserDO)
            .where(MemberUserDO.id.in_(ordered_ids))
            .order_by(MemberUserDO.id.asc())
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return list(result.scalars().all())

    async def update_login_info(self, user_id: int, login_ip: str, login_date: datetime) -> None:
        """更新会员最后登录 IP 与时间。"""
        await self.update_by_id(MemberUserDO(id=user_id, login_ip=login_ip, login_date=login_date))

    async def select_count_by_group_id(self, group_id: int) -> int:
        """统计归属指定分组的有效会员数。"""
        return await self.count(MemberUserDO.group_id == group_id)

    async def select_count_by_level_id(self, level_id: int) -> int:
        """统计归属指定等级的有效会员数。"""
        return await self.count(MemberUserDO.level_id == level_id)

    async def select_count_by_tag_id(self, tag_id: int) -> int:
        """统计包含指定标签的有效会员数。"""
        return await self.count(JsonArrayContains(MemberUserDO.tag_ids, str(tag_id)))

    async def select_list_by_nickname_like(self, nickname: str) -> list[MemberUserDO]:
        """按会员昵称模糊查询有效会员。"""
        result = await self.read(
            select(MemberUserDO)
            .where(MemberUserDO.nickname.icontains(nickname, autoescape=True, escape="\\"))
            .order_by(MemberUserDO.id.desc())
        )
        return list(result.scalars().all())

    async def select_page(self, req_vo: MemberUserPageReqVO) -> PageResult[MemberUserDO]:
        """按多维可选条件分页查询会员用户。"""
        stmt = select(MemberUserDO)
        if req_vo.mobile:
            stmt = stmt.where(
                MemberUserDO.mobile.icontains(req_vo.mobile, autoescape=True, escape="\\")
            )
        if req_vo.email:
            stmt = stmt.where(
                MemberUserDO.email.icontains(req_vo.email, autoescape=True, escape="\\")
            )
        if req_vo.nickname:
            stmt = stmt.where(
                MemberUserDO.nickname.icontains(req_vo.nickname, autoescape=True, escape="\\")
            )
        if req_vo.status is not None:
            stmt = stmt.where(MemberUserDO.status == req_vo.status)
        if req_vo.login_date is not None:
            start_time, end_time = req_vo.login_date
            stmt = stmt.where(MemberUserDO.login_date.between(start_time, end_time))
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(MemberUserDO.create_time.between(start_time, end_time))
        if req_vo.level_id is not None:
            stmt = stmt.where(MemberUserDO.level_id == req_vo.level_id)
        if req_vo.group_id is not None:
            stmt = stmt.where(MemberUserDO.group_id == req_vo.group_id)
        if req_vo.tag_ids:
            stmt = stmt.where(
                or_(*(JsonArrayContains(MemberUserDO.tag_ids, str(tid)) for tid in req_vo.tag_ids))
            )
        stmt = stmt.order_by(MemberUserDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    async def select_simple_page(
        self, req_vo: MemberUserSimplePageReqVO
    ) -> PageResult[MemberUserDO]:
        """按昵称模糊匹配或完整 11 位手机号精确匹配分页查询启用会员。"""
        stmt = select(MemberUserDO).where(MemberUserDO.status == StatusEnum.ENABLE.code)
        if req_vo.keyword:
            keyword = req_vo.keyword.strip()
            if keyword:
                nickname_condition = MemberUserDO.nickname.icontains(
                    keyword, autoescape=True, escape="\\"
                )
                if ValidationUtils.validate_mobile(keyword):
                    stmt = stmt.where(or_(nickname_condition, MemberUserDO.mobile == keyword))
                else:
                    stmt = stmt.where(nickname_condition)
        stmt = stmt.order_by(MemberUserDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.controller.admin.point.vo.member_point_record_page_req_vo import (
    MemberPointRecordPageReqVO,
)
from module_member.controller.app.point.vo.app_member_point_record_page_req_vo import (
    AppMemberPointRecordPageReqVO,
)
from module_member.dal.dataobject.point.member_point_record_do import MemberPointRecordDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.definitions.enums.point.member_point_action_enum import MemberPointActionEnum


@mapper()
class MemberPointRecordMapper(BaseMapper[MemberPointRecordDO]):
    """会员积分记录数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberPointRecordDO)

    async def select_page_by_admin(
        self, req_vo: MemberPointRecordPageReqVO, user_ids: Collection[int] | None = None
    ) -> PageResult[MemberPointRecordDO]:
        """后台按条件分页查询会员积分流水。"""
        stmt = select(MemberPointRecordDO)
        if user_ids is not None:
            stmt = stmt.where(MemberPointRecordDO.user_id.in_(user_ids))
        if req_vo.user_id is not None:
            stmt = stmt.where(MemberPointRecordDO.user_id == req_vo.user_id)
        if req_vo.biz_type is not None:
            stmt = stmt.where(MemberPointRecordDO.biz_type == req_vo.biz_type)
        if req_vo.action is not None:
            stmt = stmt.where(MemberPointRecordDO.action == req_vo.action)
        if req_vo.title:
            stmt = stmt.where(
                MemberPointRecordDO.title.icontains(req_vo.title, autoescape=True, escape="\\")
            )
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(MemberPointRecordDO.create_time.between(start_time, end_time))
        stmt = stmt.order_by(MemberPointRecordDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    async def select_page_by_app(
        self, user_id: int, req_vo: AppMemberPointRecordPageReqVO
    ) -> PageResult[MemberPointRecordDO]:
        """App 端分页查询指定会员本人的积分流水。"""
        stmt = select(MemberPointRecordDO).where(MemberPointRecordDO.user_id == user_id)
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(MemberPointRecordDO.create_time.between(start_time, end_time))
        if req_vo.add_status is not None:
            if req_vo.add_status:
                stmt = stmt.where(MemberPointRecordDO.point > 0)
            else:
                stmt = stmt.where(MemberPointRecordDO.point < 0)
        stmt = stmt.order_by(MemberPointRecordDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    async def select_by_biz_key(
        self, user_id: int, biz_type: int, biz_id: str, action: int
    ) -> MemberPointRecordDO | None:
        """按幂等业务键从主库查询是否已存在积分流水。"""
        result = await self.read_from_primary(
            select(MemberPointRecordDO).where(
                MemberPointRecordDO.user_id == user_id,
                MemberPointRecordDO.biz_type == biz_type,
                MemberPointRecordDO.biz_id == biz_id,
                MemberPointRecordDO.action == action,
            )
        )
        return result.scalar_one_or_none()

    async def select_list_by_biz_type_and_biz_id(
        self, biz_type: int, biz_id: str
    ) -> list[MemberPointRecordDO]:
        """按业务类型和业务编号从主库查询全部未删除积分流水（用于管理员操作键唯一核对）。"""
        result = await self.read_from_primary(
            select(MemberPointRecordDO)
            .where(
                MemberPointRecordDO.biz_type == biz_type,
                MemberPointRecordDO.biz_id == biz_id,
            )
            .order_by(MemberPointRecordDO.id.asc())
        )
        return list(result.scalars().all())

    async def select_by_user_biz_actions(
        self, user_id: int, biz_type: int, biz_id: str, actions: Collection[int]
    ) -> list[MemberPointRecordDO]:
        """按会员、业务类型、业务编号及动作集合从主库查询流水，用于拦截同键异额或反向写入。"""
        if not actions:
            return []
        result = await self.read_from_primary(
            select(MemberPointRecordDO)
            .where(
                MemberPointRecordDO.user_id == user_id,
                MemberPointRecordDO.biz_type == biz_type,
                MemberPointRecordDO.biz_id == biz_id,
                MemberPointRecordDO.action.in_(actions),
            )
            .order_by(MemberPointRecordDO.id.asc())
        )
        return list(result.scalars().all())

    async def select_remaining_records_for_update(
        self, user_id: int, *, expected_total: int
    ) -> list[MemberPointRecordDO]:
        """锁定会员全部仍有剩余可用额的获取批次；快路径两阶段主键锁，若与账户余额不等则 Current Read 重读。"""
        id_stmt = select(MemberPointRecordDO.id).where(
            MemberPointRecordDO.user_id == user_id,
            MemberPointRecordDO.action == MemberPointActionEnum.ADD.code,
            MemberPointRecordDO.remaining_point > 0,
        )
        candidate_ids = list((await self.read_from_primary(id_stmt)).scalars().all())
        if candidate_ids:
            locked = await self.select_by_ids_for_update(candidate_ids)
            remaining = [item for item in locked if item.remaining_point > 0]
        else:
            remaining = []

        if sum(item.remaining_point for item in remaining) != expected_total:
            current_stmt = (
                select(MemberPointRecordDO)
                .where(
                    MemberPointRecordDO.user_id == user_id,
                    MemberPointRecordDO.action == MemberPointActionEnum.ADD.code,
                    MemberPointRecordDO.remaining_point > 0,
                )
                .order_by(MemberPointRecordDO.id.asc())
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            remaining = list((await self.execute(current_stmt)).scalars().all())

        remaining.sort(
            key=lambda item: (
                (0, item.expire_time, item.id)
                if item.expire_time is not None
                else (1, datetime.max, item.id)
            )
        )
        return remaining

    async def select_frozen_records_for_update(
        self, user_id: int, *, expected_total: int
    ) -> list[MemberPointRecordDO]:
        """锁定会员全部仍有冻结额的获取批次；快路径两阶段主键锁，若与账户冻结额不等则 Current Read 重读。"""
        id_stmt = select(MemberPointRecordDO.id).where(
            MemberPointRecordDO.user_id == user_id,
            MemberPointRecordDO.action == MemberPointActionEnum.ADD.code,
            MemberPointRecordDO.frozen_point > 0,
        )
        candidate_ids = list((await self.read_from_primary(id_stmt)).scalars().all())
        if candidate_ids:
            locked = await self.select_by_ids_for_update(candidate_ids)
            frozen = [item for item in locked if item.frozen_point > 0]
        else:
            frozen = []

        if sum(item.frozen_point for item in frozen) != expected_total:
            current_stmt = (
                select(MemberPointRecordDO)
                .where(
                    MemberPointRecordDO.user_id == user_id,
                    MemberPointRecordDO.action == MemberPointActionEnum.ADD.code,
                    MemberPointRecordDO.frozen_point > 0,
                )
                .order_by(MemberPointRecordDO.id.asc())
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            frozen = list((await self.execute(current_stmt)).scalars().all())

        frozen.sort(
            key=lambda item: (
                (0, item.expire_time, item.id)
                if item.expire_time is not None
                else (1, datetime.max, item.id)
            )
        )
        return frozen

    async def select_expired_available_records(
        self, now_utc: datetime, limit: int
    ) -> list[MemberPointRecordDO]:
        """在限量前排除已注销会员的历史流水，只取已到期的剩余可用积分。"""
        stmt = (
            select(MemberPointRecordDO)
            .join(MemberUserDO, MemberUserDO.id == MemberPointRecordDO.user_id)
            .where(
                MemberUserDO.deleted.is_(False),
                MemberPointRecordDO.action == MemberPointActionEnum.ADD.code,
                MemberPointRecordDO.remaining_point > 0,
                MemberPointRecordDO.expire_time.is_not(None),
                MemberPointRecordDO.expire_time <= now_utc,
            )
            .order_by(MemberPointRecordDO.expire_time.asc(), MemberPointRecordDO.id.asc())
            .limit(limit)
        )
        result = await self.read_from_primary(stmt)
        return list(result.scalars().all())

    async def select_by_ids_for_update(
        self, record_ids: Collection[int]
    ) -> list[MemberPointRecordDO]:
        """在事务内按主键升序锁定并刷新读取指定积分记录。"""
        if not record_ids:
            return []
        result = await self.execute(
            select(MemberPointRecordDO)
            .where(MemberPointRecordDO.id.in_(record_ids))
            .order_by(MemberPointRecordDO.id.asc())
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return list(result.scalars().all())

    async def update_remaining_point(self, record_id: int, remaining_point: int) -> int:
        """更新指定获取批次的剩余可用积分。"""
        return await self.update_by_condition(
            {"remaining_point": remaining_point}, MemberPointRecordDO.id == record_id
        )

    async def update_batch_points(
        self, record_id: int, *, remaining_point: int, frozen_point: int
    ) -> int:
        """原子更新指定获取批次的剩余可用积分与冻结积分。"""
        return await self.update_by_condition(
            {"remaining_point": remaining_point, "frozen_point": frozen_point},
            MemberPointRecordDO.id == record_id,
        )

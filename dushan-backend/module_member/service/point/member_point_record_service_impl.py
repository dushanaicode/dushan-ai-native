from __future__ import annotations

from collections.abc import Collection
from datetime import datetime
from typing import override

from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageResult
from framework.starter_di.public import Inject, service
from module_member.controller.admin.point.vo.member_point_record_page_req_vo import (
    MemberPointRecordPageReqVO,
)
from module_member.controller.app.point.vo.app_member_point_record_page_req_vo import (
    AppMemberPointRecordPageReqVO,
)
from module_member.dal.dataobject.point.member_point_record_do import MemberPointRecordDO
from module_member.dal.mapper.point.member_point_record_mapper import MemberPointRecordMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)
from module_member.service.point.bo.member_point_operate_bo import MemberPointOperateBO
from module_member.service.point.member_point_account_service import MemberPointAccountService
from module_member.service.point.member_point_record_service import MemberPointRecordService

_MAX_INT32 = 2_147_483_647


@service(interface=MemberPointRecordService)
class MemberPointRecordServiceImpl(MemberPointRecordService):
    """会员积分记录服务实现。"""

    member_point_record_mapper: MemberPointRecordMapper = Inject()
    member_point_account_service: MemberPointAccountService = Inject()
    member_user_mapper: MemberUserMapper = Inject()

    @override
    async def get_point_record_page(
        self, page_req_vo: MemberPointRecordPageReqVO
    ) -> PageResult[MemberPointRecordDO]:
        """后台分页查询会员积分记录，昵称条件先解析匹配会员编号。"""
        user_ids: set[int] | None = None
        if page_req_vo.nickname:
            users = await self.member_user_mapper.select_list_by_nickname_like(page_req_vo.nickname)
            if not users:
                return PageResult.empty()
            user_ids = {user.id for user in users}
        return await self.member_point_record_mapper.select_page_by_admin(page_req_vo, user_ids)

    @override
    async def get_user_point_record_page(
        self, user_id: int, page_req_vo: AppMemberPointRecordPageReqVO
    ) -> PageResult[MemberPointRecordDO]:
        """App 端分页查询指定会员本人的积分记录。"""
        return await self.member_point_record_mapper.select_page_by_app(user_id, page_req_vo)

    @staticmethod
    def _validate_point_and_biz_id(point: int, biz_id: str) -> str:
        if isinstance(point, bool) or not isinstance(point, int):
            raise IllegalArgumentException(msg="变动积分必须为整数")
        if point == 0:
            raise IllegalArgumentException(msg="变动积分不能为 0")
        if abs(point) > _MAX_INT32:
            raise IllegalArgumentException(msg="变动积分超出允许范围")
        if not isinstance(biz_id, str) or not biz_id.strip():
            raise IllegalArgumentException(msg="业务编号不能为空")
        normalized = biz_id.strip()
        if len(normalized) > 64:
            raise IllegalArgumentException(msg="业务编号长度不能超过 64")
        return normalized

    @override
    async def create_point_record(
        self,
        user_id: int,
        point: int,
        biz_type: MemberPointBizTypeEnum,
        biz_id: str,
        *,
        now: datetime | None = None,
    ) -> None:
        """按带符号积分值增减积分并委托积分账户服务执行原子变更。"""
        normalized_biz_id = self._validate_point_and_biz_id(point, biz_id)
        if point > 0:
            await self.member_point_account_service.add_point(
                MemberPointOperateBO(
                    user_id=user_id,
                    point=point,
                    biz_type=biz_type.code,
                    biz_id=normalized_biz_id,
                    title=biz_type.label,
                    description=biz_type.format_description(point),
                ),
                now=now,
            )
        else:
            await self.member_point_account_service.reduce_point(
                MemberPointOperateBO(
                    user_id=user_id,
                    point=-point,
                    biz_type=biz_type.code,
                    biz_id=normalized_biz_id,
                    title=biz_type.label,
                    description=biz_type.format_description(point),
                ),
                now=now,
            )

    @override
    async def create_admin_point_record(
        self,
        user_id: int,
        change_point: int,
        biz_id: str,
        operator_id: int | None = None,
    ) -> None:
        """管理员调账要求提供稳定业务键，按该键绑定主体、方向与变动额度执行幂等写账。"""
        normalized_biz_id = self._validate_point_and_biz_id(change_point, biz_id)
        description = (
            f"管理员({operator_id})修改 {change_point} 积分"
            if operator_id is not None
            else MemberPointBizTypeEnum.ADMIN.format_description(change_point)
        )
        operate_bo = MemberPointOperateBO(
            user_id=user_id,
            point=abs(change_point),
            biz_type=MemberPointBizTypeEnum.ADMIN.code,
            biz_id=normalized_biz_id,
            title=MemberPointBizTypeEnum.ADMIN.label,
            description=description,
        )
        if change_point > 0:
            await self.member_point_account_service.add_point(operate_bo)
        else:
            await self.member_point_account_service.reduce_point(operate_bo)

    @override
    async def get_admin_point_adjustment(
        self, user_id: int, biz_id: str
    ) -> MemberPointRecordDO | None:
        """按会员与调账业务键从主库查询管理员调账结果，异会员复用键时直接报冲突。"""
        if not isinstance(biz_id, str) or not biz_id.strip():
            raise IllegalArgumentException(msg="调账业务键不能为空")
        normalized_biz_id = biz_id.strip()
        if len(normalized_biz_id) > 64:
            raise IllegalArgumentException(msg="调账业务键长度不能超过 64")
        records = await self.member_point_record_mapper.select_list_by_biz_type_and_biz_id(
            MemberPointBizTypeEnum.ADMIN.code, normalized_biz_id
        )
        if not records:
            return None
        if len(records) > 1:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                normalized_biz_id,
                msg="调账业务键存在冲突记录：biz_id={}",
                message_key="member.point_record.adjustment_conflict",
            )
        record = records[0]
        if record.user_id != user_id:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                normalized_biz_id,
                msg="调账业务键已归属其他会员，不能复用：biz_id={}",
                message_key="member.point_record.adjustment_reused",
            )
        return record

    @override
    async def get_user_nickname_map(self, user_ids: Collection[int]) -> dict[int, str | None]:
        """批量查询会员编号对应的昵称映射。"""
        users = await self.member_user_mapper.select_by_ids(user_ids)
        return {user.id: user.nickname for user in users}

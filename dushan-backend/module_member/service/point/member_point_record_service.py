from __future__ import annotations

from collections.abc import Collection
from datetime import datetime
from typing import Protocol, runtime_checkable

from framework.common.page import PageResult
from module_member.controller.admin.point.vo.member_point_record_page_req_vo import (
    MemberPointRecordPageReqVO,
)
from module_member.controller.app.point.vo.app_member_point_record_page_req_vo import (
    AppMemberPointRecordPageReqVO,
)
from module_member.dal.dataobject.point.member_point_record_do import MemberPointRecordDO
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)


@runtime_checkable
class MemberPointRecordService(Protocol):
    """会员积分记录服务接口。"""

    async def get_point_record_page(
        self, page_req_vo: MemberPointRecordPageReqVO
    ) -> PageResult[MemberPointRecordDO]:
        """后台分页查询会员积分记录（支持按昵称筛选）。"""
        ...

    async def get_user_point_record_page(
        self, user_id: int, page_req_vo: AppMemberPointRecordPageReqVO
    ) -> PageResult[MemberPointRecordDO]:
        """App 端分页查询指定会员本人的积分记录。"""
        ...

    async def create_point_record(
        self,
        user_id: int,
        point: int,
        biz_type: MemberPointBizTypeEnum,
        biz_id: str,
        *,
        now: datetime | None = None,
    ) -> None:
        """按带符号积分值增减积分并写入流水（零变动直接拒绝）。"""
        ...

    async def create_admin_point_record(
        self,
        user_id: int,
        change_point: int,
        biz_id: str,
        operator_id: int | None = None,
    ) -> None:
        """管理员调账入口，要求调用方传入稳定业务键，服务端校验载荷一致性。"""
        ...

    async def get_admin_point_adjustment(
        self, user_id: int, biz_id: str
    ) -> MemberPointRecordDO | None:
        """按会员与调账业务键查询管理员调账流水，若该键已归属其他会员则报冲突。"""
        ...

    async def get_user_nickname_map(self, user_ids: Collection[int]) -> dict[int, str | None]:
        """批量查询会员编号对应的昵称映射。"""
        ...

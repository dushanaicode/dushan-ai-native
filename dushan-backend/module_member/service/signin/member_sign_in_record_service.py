from __future__ import annotations

from collections.abc import Collection
from datetime import datetime
from typing import Protocol, runtime_checkable

from framework.common.page import PageQuery, PageResult
from module_member.controller.admin.signin.vo.record.member_sign_in_record_page_req_vo import (
    MemberSignInRecordPageReqVO,
)
from module_member.controller.app.signin.vo.record.app_member_sign_in_record_summary_resp_vo import (
    AppMemberSignInRecordSummaryRespVO,
)
from module_member.dal.dataobject.signin.member_sign_in_record_do import MemberSignInRecordDO


@runtime_checkable
class MemberSignInRecordService(Protocol):
    """会员签到记录服务接口。"""

    async def get_sign_in_record_summary(
        self, user_id: int, *, now: datetime | None = None
    ) -> AppMemberSignInRecordSummaryRespVO:
        """查询会员个人签到统计（总签到天数、连续天数、今日是否已签）。"""
        ...

    async def get_sign_in_record_page(
        self, page_req_vo: MemberSignInRecordPageReqVO
    ) -> PageResult[MemberSignInRecordDO]:
        """后台分页查询会员签到记录（支持按昵称与签到日期范围筛选）。"""
        ...

    async def get_user_sign_record_page(
        self, user_id: int, page_query: PageQuery
    ) -> PageResult[MemberSignInRecordDO]:
        """App 端分页查询指定会员本人的签到记录。"""
        ...

    async def create_sign_record(
        self, user_id: int, *, now: datetime | None = None
    ) -> MemberSignInRecordDO:
        """执行每日签到，按本地日历日唯一约束防并发重签并同事务发放积分与经验。"""
        ...

    async def get_user_nickname_map(self, user_ids: Collection[int]) -> dict[int, str | None]:
        """批量查询会员编号对应的昵称映射。"""
        ...

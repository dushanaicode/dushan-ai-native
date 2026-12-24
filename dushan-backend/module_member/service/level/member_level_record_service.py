from __future__ import annotations

from collections.abc import Collection
from typing import Protocol, runtime_checkable

from framework.common.page import PageResult
from module_member.controller.admin.level.vo.record.member_level_record_page_req_vo import (
    MemberLevelRecordPageReqVO,
)
from module_member.dal.dataobject.level.member_level_record_do import MemberLevelRecordDO


@runtime_checkable
class MemberLevelRecordService(Protocol):
    """会员等级记录服务接口。"""

    async def get_level_record(self, record_id: int) -> MemberLevelRecordDO | None:
        """按编号查询会员等级记录。"""
        ...

    async def get_level_record_page(
        self, page_req_vo: MemberLevelRecordPageReqVO
    ) -> PageResult[MemberLevelRecordDO]:
        """后台分页查询会员等级记录（支持按会员昵称筛选）。"""
        ...

    async def create_level_record(self, level_record: MemberLevelRecordDO) -> int:
        """新增一条会员等级变更记录并返回主键编号。"""
        ...

    async def get_user_nickname_map(self, user_ids: Collection[int]) -> dict[int, str | None]:
        """批量查询会员编号对应的昵称映射。"""
        ...

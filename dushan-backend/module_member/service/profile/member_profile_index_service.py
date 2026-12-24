from __future__ import annotations

from collections.abc import Collection
from typing import Protocol, runtime_checkable

from framework.common.page import PageResult
from module_member.controller.admin.profile.vo.member_profile_index_page_req_vo import (
    MemberProfileIndexPageReqVO,
)
from module_member.controller.admin.profile.vo.member_profile_index_save_req_vo import (
    MemberProfileIndexSaveReqVO,
)
from module_member.dal.dataobject.profile.member_profile_index_do import MemberProfileIndexDO


@runtime_checkable
class MemberProfileIndexService(Protocol):
    """会员画像指标 Service 接口。"""

    async def create_profile_index(self, create_req_vo: MemberProfileIndexSaveReqVO) -> int:
        """创建画像指标并返回编号。"""
        ...

    async def update_profile_index(self, update_req_vo: MemberProfileIndexSaveReqVO) -> None:
        """更新画像指标。"""
        ...

    async def update_profile_index_status(self, profile_index_id: int, status: int) -> None:
        """锁定并仅更新画像指标状态。"""
        ...

    async def delete_profile_index(self, profile_index_id: int) -> None:
        """软删除画像指标。"""
        ...

    async def get_profile_index(self, profile_index_id: int) -> MemberProfileIndexDO | None:
        """按编号查询画像指标。"""
        ...

    async def get_profile_index_list(
        self, ids: Collection[int] | None = None
    ) -> list[MemberProfileIndexDO]:
        """按编号集合或全量查询画像指标列表。"""
        ...

    async def get_profile_index_page(
        self, page_req_vo: MemberProfileIndexPageReqVO
    ) -> PageResult[MemberProfileIndexDO]:
        """分页查询画像指标。"""
        ...

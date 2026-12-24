from __future__ import annotations

from collections.abc import Collection
from typing import Protocol, runtime_checkable

from framework.common.page import PageResult
from module_member.controller.admin.group.vo.member_group_create_req_vo import (
    MemberGroupCreateReqVO,
)
from module_member.controller.admin.group.vo.member_group_page_req_vo import MemberGroupPageReqVO
from module_member.controller.admin.group.vo.member_group_update_req_vo import (
    MemberGroupUpdateReqVO,
)
from module_member.dal.dataobject.group.member_group_do import MemberGroupDO


@runtime_checkable
class MemberGroupService(Protocol):
    """会员分组业务接口。"""

    async def create_group(self, create_req_vo: MemberGroupCreateReqVO) -> int:
        """创建会员分组并返回编号。"""
        ...

    async def update_group(self, update_req_vo: MemberGroupUpdateReqVO) -> None:
        """更新会员分组。"""
        ...

    async def update_group_status(self, group_id: int, status: int) -> None:
        """锁定并仅更新会员分组状态。"""
        ...

    async def lock_group_for_assignment(
        self, group_id: int, *, require_enabled: bool
    ) -> MemberGroupDO:
        """在事务内行锁会员分组并校验存在性及可选启用状态。"""
        ...

    async def delete_group(self, group_id: int) -> None:
        """删除会员分组。"""
        ...

    async def get_group(self, group_id: int) -> MemberGroupDO | None:
        """按编号查询会员分组。"""
        ...

    async def get_group_list(self, ids: Collection[int]) -> list[MemberGroupDO]:
        """按编号集合批量查询会员分组。"""
        ...

    async def get_group_page(self, page_req_vo: MemberGroupPageReqVO) -> PageResult[MemberGroupDO]:
        """分页查询会员分组。"""
        ...

    async def get_group_list_by_status(self, status: int) -> list[MemberGroupDO]:
        """按状态查询会员分组列表。"""
        ...

    async def get_enable_group_list(self) -> list[MemberGroupDO]:
        """查询已启用的会员分组列表。"""
        ...

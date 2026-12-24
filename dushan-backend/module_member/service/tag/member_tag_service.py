from __future__ import annotations

from collections.abc import Collection
from typing import Protocol, runtime_checkable

from framework.common.page import PageResult
from module_member.controller.admin.tag.vo.member_tag_create_req_vo import MemberTagCreateReqVO
from module_member.controller.admin.tag.vo.member_tag_page_req_vo import MemberTagPageReqVO
from module_member.controller.admin.tag.vo.member_tag_update_req_vo import MemberTagUpdateReqVO
from module_member.controller.admin.tag.vo.member_user_tag_update_req_vo import (
    MemberUserTagUpdateReqVO,
)
from module_member.dal.dataobject.tag.member_tag_do import MemberTagDO


@runtime_checkable
class MemberTagService(Protocol):
    """会员标签业务接口。"""

    async def create_tag(self, create_req_vo: MemberTagCreateReqVO) -> int:
        """创建会员标签并返回编号。"""
        ...

    async def update_tag(self, update_req_vo: MemberTagUpdateReqVO) -> None:
        """更新会员标签。"""
        ...

    async def delete_tag(self, tag_id: int) -> None:
        """删除会员标签。"""
        ...

    async def get_tag(self, tag_id: int) -> MemberTagDO | None:
        """按编号查询会员标签。"""
        ...

    async def get_tag_list(self, ids: Collection[int] | None = None) -> list[MemberTagDO]:
        """查询标签列表；ids 为 None 时返回全部标签。"""
        ...

    async def validate_tag_list(self, ids: Collection[int]) -> None:
        """校验标签编号集合全部存在。"""
        ...

    async def get_tag_page(self, page_req_vo: MemberTagPageReqVO) -> PageResult[MemberTagDO]:
        """分页查询会员标签。"""
        ...

    async def update_user_tag(self, req_vo: MemberUserTagUpdateReqVO) -> None:
        """批量给会员添加或移出标签。"""
        ...

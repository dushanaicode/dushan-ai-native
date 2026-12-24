from __future__ import annotations

from collections.abc import Collection
from typing import Protocol, runtime_checkable

from framework.common.page import PageQuery, PageResult
from module_member.controller.admin.level.vo.experience.member_experience_record_page_req_vo import (
    MemberExperienceRecordPageReqVO,
)
from module_member.dal.dataobject.level.member_experience_record_do import MemberExperienceRecordDO
from module_member.definitions.enums.level.member_experience_biz_type_enum import (
    MemberExperienceBizTypeEnum,
)


@runtime_checkable
class MemberExperienceRecordService(Protocol):
    """会员经验记录服务接口。"""

    async def get_experience_record(self, record_id: int) -> MemberExperienceRecordDO | None:
        """按编号查询会员经验记录。"""
        ...

    async def get_experience_record_page(
        self, page_req_vo: MemberExperienceRecordPageReqVO
    ) -> PageResult[MemberExperienceRecordDO]:
        """后台分页查询会员经验记录（支持按会员昵称筛选）。"""
        ...

    async def get_user_experience_record_page(
        self, user_id: int, page_query: PageQuery
    ) -> PageResult[MemberExperienceRecordDO]:
        """App 端分页查询指定会员本人的经验记录。"""
        ...

    async def get_experience_record_by_biz_key(
        self,
        user_id: int,
        biz_type: MemberExperienceBizTypeEnum,
        biz_id: str,
    ) -> MemberExperienceRecordDO | None:
        """按会员、业务类型与业务编号从主库查询经验记录。"""
        ...

    async def create_experience_record(
        self,
        user_id: int,
        experience: int,
        total_experience: int,
        biz_type: MemberExperienceBizTypeEnum,
        biz_id: str,
    ) -> int:
        """写入一条会员经验变更记录并返回主键编号。"""
        ...

    async def get_user_nickname_map(self, user_ids: Collection[int]) -> dict[int, str | None]:
        """批量查询会员编号对应的昵称映射。"""
        ...

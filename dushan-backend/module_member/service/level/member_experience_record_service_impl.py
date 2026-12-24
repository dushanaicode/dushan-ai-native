from __future__ import annotations

from collections.abc import Collection
from typing import override

from framework.common.exception import IllegalArgumentException
from framework.common.page import PageQuery, PageResult
from framework.starter_database.public import transactional
from framework.starter_di.public import Inject, service
from module_member.controller.admin.level.vo.experience.member_experience_record_page_req_vo import (
    MemberExperienceRecordPageReqVO,
)
from module_member.dal.dataobject.level.member_experience_record_do import MemberExperienceRecordDO
from module_member.dal.mapper.level.member_experience_record_mapper import (
    MemberExperienceRecordMapper,
)
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.enums.level.member_experience_biz_type_enum import (
    MemberExperienceBizTypeEnum,
)
from module_member.service.level.member_experience_record_service import (
    MemberExperienceRecordService,
)


@service(interface=MemberExperienceRecordService)
class MemberExperienceRecordServiceImpl(MemberExperienceRecordService):
    """会员经验记录服务实现。"""

    member_experience_record_mapper: MemberExperienceRecordMapper = Inject()
    member_user_mapper: MemberUserMapper = Inject()

    @override
    async def get_experience_record(self, record_id: int) -> MemberExperienceRecordDO | None:
        """按编号查询会员经验记录。"""
        return await self.member_experience_record_mapper.select_by_id(record_id)

    @override
    async def get_experience_record_page(
        self, page_req_vo: MemberExperienceRecordPageReqVO
    ) -> PageResult[MemberExperienceRecordDO]:
        """后台分页查询会员经验记录，昵称条件先解析匹配会员编号。"""
        user_ids: set[int] | None = None
        if page_req_vo.nickname:
            users = await self.member_user_mapper.select_list_by_nickname_like(page_req_vo.nickname)
            if not users:
                return PageResult.empty()
            user_ids = {user.id for user in users}
        return await self.member_experience_record_mapper.select_page(page_req_vo, user_ids)

    @override
    async def get_user_experience_record_page(
        self, user_id: int, page_query: PageQuery
    ) -> PageResult[MemberExperienceRecordDO]:
        """App 端分页查询指定会员本人的经验记录。"""
        return await self.member_experience_record_mapper.select_page_by_user_id(
            user_id, page_query
        )

    @override
    async def get_experience_record_by_biz_key(
        self,
        user_id: int,
        biz_type: MemberExperienceBizTypeEnum,
        biz_id: str,
    ) -> MemberExperienceRecordDO | None:
        """按会员、业务类型与业务编号从主库查询经验记录。"""
        return await self.member_experience_record_mapper.select_by_biz_key(
            user_id, biz_type.code, biz_id
        )

    @override
    @transactional
    async def create_experience_record(
        self,
        user_id: int,
        experience: int,
        total_experience: int,
        biz_type: MemberExperienceBizTypeEnum,
        biz_id: str,
    ) -> int:
        """写入一条会员经验变更记录并返回主键编号。"""
        if isinstance(experience, bool) or not isinstance(experience, int) or experience == 0:
            raise IllegalArgumentException(msg="变动经验必须为非零整数")
        if (
            isinstance(total_experience, bool)
            or not isinstance(total_experience, int)
            or total_experience < 0
        ):
            raise IllegalArgumentException(msg="变更后总经验不能为负数")
        if not isinstance(biz_id, str) or not biz_id.strip():
            raise IllegalArgumentException(msg="经验业务编号不能为空")
        normalized_biz_id = biz_id.strip()
        if len(normalized_biz_id) > 64:
            raise IllegalArgumentException(msg="经验业务编号长度不能超过 64")
        record = MemberExperienceRecordDO(
            user_id=user_id,
            experience=experience,
            total_experience=total_experience,
            biz_id=normalized_biz_id,
            biz_type=biz_type.code,
            title=biz_type.label,
            description=biz_type.format_description(experience),
        )
        await self.member_experience_record_mapper.insert(record)
        return record.id

    @override
    async def get_user_nickname_map(self, user_ids: Collection[int]) -> dict[int, str | None]:
        """批量查询会员编号对应的昵称映射。"""
        users = await self.member_user_mapper.select_by_ids(user_ids)
        return {user.id: user.nickname for user in users}

from __future__ import annotations

from collections.abc import Collection
from typing import override

from framework.common.page import PageResult
from framework.starter_database.public import transactional
from framework.starter_di.public import Inject, service
from module_member.controller.admin.level.vo.record.member_level_record_page_req_vo import (
    MemberLevelRecordPageReqVO,
)
from module_member.dal.dataobject.level.member_level_record_do import MemberLevelRecordDO
from module_member.dal.mapper.level.member_level_record_mapper import MemberLevelRecordMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.service.level.member_level_record_service import MemberLevelRecordService


@service(interface=MemberLevelRecordService)
class MemberLevelRecordServiceImpl(MemberLevelRecordService):
    """会员等级记录服务实现。"""

    member_level_record_mapper: MemberLevelRecordMapper = Inject()
    member_user_mapper: MemberUserMapper = Inject()

    @override
    async def get_level_record(self, record_id: int) -> MemberLevelRecordDO | None:
        """按编号查询会员等级记录。"""
        return await self.member_level_record_mapper.select_by_id(record_id)

    @override
    async def get_level_record_page(
        self, page_req_vo: MemberLevelRecordPageReqVO
    ) -> PageResult[MemberLevelRecordDO]:
        """后台分页查询会员等级记录，昵称条件优先通过会员表解析编号集合。"""
        user_ids: set[int] | None = None
        if page_req_vo.nickname:
            users = await self.member_user_mapper.select_list_by_nickname_like(page_req_vo.nickname)
            if not users:
                return PageResult.empty()
            user_ids = {user.id for user in users}
        return await self.member_level_record_mapper.select_page(page_req_vo, user_ids)

    @override
    @transactional
    async def create_level_record(self, level_record: MemberLevelRecordDO) -> int:
        """新增一条会员等级变更记录并返回主键编号。"""
        await self.member_level_record_mapper.insert(level_record)
        return level_record.id

    @override
    async def get_user_nickname_map(self, user_ids: Collection[int]) -> dict[int, str | None]:
        """批量查询会员编号对应的昵称映射。"""
        users = await self.member_user_mapper.select_by_ids(user_ids)
        return {user.id: user.nickname for user in users}

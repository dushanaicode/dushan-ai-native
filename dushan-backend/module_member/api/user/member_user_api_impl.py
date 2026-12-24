from __future__ import annotations

from collections.abc import Collection
from typing import override

from sqlalchemy import select

from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from framework.starter_di.public import Inject, service
from module_member.api.user.dto.member_user_resp_dto import MemberUserRespDTO
from module_member.api.user.member_user_api import MemberUserApi
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.user.member_user_service import MemberUserService


@service(interface=MemberUserApi)
class MemberUserApiImpl(MemberUserApi):
    """会员用户跨模块 API 实现。"""

    members: MemberUserMapper = Inject()
    member_user_service: MemberUserService = Inject()

    @override
    async def get_user(self, user_id: int) -> MemberUserRespDTO | None:
        """按编号查询会员并转换为跨模块 DTO。"""
        user = await self.member_user_service.get_user(user_id)
        return None if user is None else MemberUserRespDTO.model_validate(user)

    @override
    async def lock_enabled_user(self, user_id: int) -> bool:
        user = await self.members.select_by_id_for_update(user_id)
        return user is not None and user.status == StatusEnum.ENABLE.code

    @override
    async def get_user_list(self, ids: Collection[int]) -> list[MemberUserRespDTO]:
        """按编号集合批量查询会员并转换为跨模块 DTO 列表。"""
        users = await self.member_user_service.get_user_list(ids)
        return [MemberUserRespDTO.model_validate(user) for user in users]

    @override
    async def get_user_map(self, ids: Collection[int]) -> dict[int, MemberUserRespDTO]:
        """按编号集合查询会员映射表。"""
        items = await self.get_user_list(ids)
        return {item.id: item for item in items}

    @override
    async def get_user_list_by_nickname(self, nickname: str) -> list[MemberUserRespDTO]:
        """按昵称模糊查询会员并转换为跨模块 DTO 列表。"""
        users = await self.member_user_service.get_user_list_by_nickname(nickname)
        return [MemberUserRespDTO.model_validate(user) for user in users]

    @override
    async def get_user_by_mobile(self, mobile: str) -> MemberUserRespDTO | None:
        """按手机号精确查询会员并转换为跨模块 DTO。"""
        user = await self.member_user_service.get_user_by_mobile(mobile)
        return None if user is None else MemberUserRespDTO.model_validate(user)

    @override
    async def validate_user(self, user_id: int) -> None:
        """校验会员存在，不存在时抛出 USER_NOT_EXISTS。"""
        if await self.member_user_service.get_user(user_id) is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)

    @override
    async def eligible_service_ids(self, ids: Collection[int]) -> set[int]:
        result = await self.members.read_from_primary(
            select(MemberUserDO.id).where(
                MemberUserDO.id.in_(ids),
                MemberUserDO.status == StatusEnum.ENABLE.code,
                MemberUserDO.deletion_requested_at.is_(None),
                MemberUserDO.deletion_completed_at.is_(None),
            )
        )
        return set(result.scalars())

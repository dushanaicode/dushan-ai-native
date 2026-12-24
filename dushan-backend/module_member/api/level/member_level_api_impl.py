from collections.abc import Collection
from typing import override

from framework.common.exception import IllegalArgumentException, ServiceException
from framework.starter_di.public import Inject, service
from module_member.api.level.dto.member_experience_operate_req_dto import (
    MemberExperienceOperateReqDTO,
)
from module_member.api.level.dto.member_level_resp_dto import MemberLevelRespDTO
from module_member.api.level.dto.member_user_level_update_req_dto import (
    MemberUserLevelUpdateReqDTO,
)
from module_member.api.level.member_level_api import MemberLevelApi
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.level.member_experience_biz_type_enum import (
    MemberExperienceBizTypeEnum,
)
from module_member.service.level.member_level_service import MemberLevelService


@service(interface=MemberLevelApi)
class MemberLevelApiImpl(MemberLevelApi):
    """会员等级与经验跨模块 API 实现。"""

    member_level_service: MemberLevelService = Inject()

    @override
    async def get_member_level(self, level_id: int) -> MemberLevelRespDTO | None:
        """按编号查询会员等级 DTO。"""
        level_do = await self.member_level_service.get_level(level_id)
        if level_do is None:
            return None
        return MemberLevelRespDTO.model_validate(level_do)

    @override
    async def get_member_level_list(self, level_ids: Collection[int]) -> list[MemberLevelRespDTO]:
        """批量查询会员等级 DTO 列表。"""
        levels = await self.member_level_service.get_level_list(level_ids)
        return [MemberLevelRespDTO.model_validate(item) for item in levels]

    @override
    async def get_member_level_map(
        self, level_ids: Collection[int]
    ) -> dict[int, MemberLevelRespDTO]:
        """批量查询会员等级并按编号映射。"""
        levels = await self.get_member_level_list(level_ids)
        return {item.id: item for item in levels}

    @override
    async def update_user_level(self, req_dto: MemberUserLevelUpdateReqDTO) -> None:
        """委托等级服务完成管理员调级或取消等级。"""
        await self.member_level_service.update_user_level(
            req_dto.user_id, req_dto.level_id, req_dto.reason
        )

    @override
    async def add_experience(self, req_dto: MemberExperienceOperateReqDTO) -> None:
        """校验业务类型与增加方向一致后增加会员经验。"""
        biz_type = MemberExperienceBizTypeEnum.get_by_code(req_dto.biz_type)
        if biz_type is None:
            raise ServiceException(ErrorCodeConstants.EXPERIENCE_BIZ_NOT_SUPPORT)
        if not biz_type.is_add:
            raise IllegalArgumentException(
                msg=f"业务类型 {biz_type.label} 仅支持扣减经验，不能调用增加经验接口"
            )
        await self.member_level_service.add_experience(
            req_dto.user_id, req_dto.experience, biz_type, req_dto.biz_id
        )

    @override
    async def reduce_experience(self, req_dto: MemberExperienceOperateReqDTO) -> None:
        """校验业务类型与扣减方向一致后扣减会员经验。"""
        biz_type = MemberExperienceBizTypeEnum.get_by_code(req_dto.biz_type)
        if biz_type is None:
            raise ServiceException(ErrorCodeConstants.EXPERIENCE_BIZ_NOT_SUPPORT)
        if biz_type.is_add and biz_type is not MemberExperienceBizTypeEnum.ADMIN:
            raise IllegalArgumentException(
                msg=f"业务类型 {biz_type.label} 仅支持增加经验，不能调用扣减经验接口"
            )
        await self.member_level_service.add_experience(
            req_dto.user_id, -req_dto.experience, biz_type, req_dto.biz_id
        )

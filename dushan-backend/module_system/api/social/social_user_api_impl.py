from __future__ import annotations

from typing import override

from sqlalchemy import select

from framework.common.enums import UserTypeEnum
from framework.common.exception import ServiceException
from framework.starter_database.public import transactional
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_security.public import (
    SecurityErrorCodes,
    SecurityException,
    SecuritySettings,
)
from module_system.api.social.dto.social_user_bind_req_dto import SocialUserBindReqDTO
from module_system.api.social.dto.social_user_resp_dto import SocialUserRespDTO
from module_system.api.social.dto.social_user_unbind_req_dto import SocialUserUnbindReqDTO
from module_system.api.social.social_user_api import SocialUserApi
from module_system.dal.dataobject.social.social_user_bind_do import SocialUserBindDO
from module_system.dal.dataobject.social.social_user_do import SocialUserDO
from module_system.dal.mapper.social.social_user_bind_mapper import SocialUserBindMapper
from module_system.dal.mapper.social.social_user_mapper import SocialUserMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.permission.permission_service import PermissionService
from module_system.service.social.social_user_service import SocialUserService


@service(interface=SocialUserApi)
class SocialUserApiImpl(SocialUserApi):
    social_user_service: SocialUserService = Inject()
    social_user_mapper: SocialUserMapper = Inject()
    social_user_bind_mapper: SocialUserBindMapper = Inject()
    permission_service: PermissionService = Inject()
    security_settings: SecuritySettings = Inject()

    @override
    async def bind_social_user(self, req_dto: SocialUserBindReqDTO) -> str:
        """绑定社交用户"""
        return await self.social_user_service.bind_social_user(req_dto)

    @override
    async def unbind_social_user(self, req_dto: SocialUserUnbindReqDTO) -> None:
        """解绑社交用户"""
        await self.social_user_service.unbind_social_user(
            req_dto.user_id, req_dto.user_type, req_dto.social_type, req_dto.openid
        )

    @override
    async def get_social_user_by_user_id(
        self, user_type: int, user_id: int, social_type: int
    ) -> SocialUserRespDTO | None:
        """通过用户ID获取社交用户信息，未绑定或不存在时返回 None。"""
        return await self.social_user_service.get_social_user_by_user_id(
            user_type, user_id, social_type
        )

    @override
    async def get_social_user_by_code(
        self, user_type: int, social_type: int, code: str, state: str
    ) -> SocialUserRespDTO:
        """通过授权码获取社交用户信息"""
        if not code:
            raise ValueError("code 不能为空")
        if not state:
            raise ValueError("state 不能为空")
        return await self.social_user_service.get_social_user_by_code(
            user_type, social_type, code, state
        )

    @override
    @transactional
    async def bind_authenticated_social_user(
        self,
        *,
        user_id: int,
        user_type: int,
        social_type: int,
        openid: str,
        code: str,
        state: str,
    ) -> str:
        """基于本轮刚认证落库的社交记录写入绑定关系。"""
        if user_type == UserTypeEnum.ADMIN.code:
            await self.permission_service.require_user_writable(user_id)
            suffix = "admin"
        elif user_type == UserTypeEnum.MEMBER.code:
            suffix = "member"
        else:
            raise SecurityException(SecurityErrorCodes.INVALID)
        application_id = f"{self.security_settings.application_id}-{suffix}"
        statement = select(SocialUserDO).where(
            SocialUserDO.type == social_type,
            SocialUserDO.openid == openid,
            SocialUserDO.code == code,
            SocialUserDO.state == state,
            SocialUserDO.application_id == application_id,
        )
        social_user = (await self.social_user_mapper.read(statement)).scalar_one_or_none()
        if social_user is None:
            raise ServiceException(ErrorCodeConstants.SOCIAL_USER_NOT_FOUND)
        existing = await self.social_user_bind_mapper.select_by_user_type_and_social_user_id(
            user_type, social_user.id
        )
        if existing is not None:
            if existing.user_id != user_id:
                raise ServiceException(ErrorCodeConstants.SOCIAL_USER_ALREADY_BOUND)
            await self.social_user_bind_mapper.delete_by_id_and_social_user_id(
                existing.id, social_user.id
            )
        await self.social_user_bind_mapper.delete_by_user_type_and_user_id_and_social_type(
            user_type, user_id, social_user.type
        )
        await self.social_user_bind_mapper.insert(
            SocialUserBindDO(
                user_id=user_id,
                user_type=user_type,
                social_user_id=social_user.id,
                social_type=social_user.type,
            )
        )
        return social_user.openid

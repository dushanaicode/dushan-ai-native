from __future__ import annotations

from typing import override

from framework.common.enums import UserTypeEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.starter_database.public import transactional
from framework.starter_di.public import Inject, service
from module_member.controller.app.social.vo.app_social_user_bind_req_vo import (
    AppSocialUserBindReqVO,
)
from module_member.controller.app.social.vo.app_social_user_unbind_req_vo import (
    AppSocialUserUnbindReqVO,
)
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.identity.member_identity_type_enum import (
    MemberIdentityTypeEnum,
)
from module_member.service.identity.bo.member_identity_query_bo import MemberIdentityQueryBO
from module_member.service.identity.bo.member_identity_unbind_bo import MemberIdentityUnbindBO
from module_member.service.identity.member_identity_service import MemberIdentityService
from module_member.service.social.member_social_user_service import MemberSocialUserService
from module_system.api.social.dto.social_user_bind_req_dto import SocialUserBindReqDTO
from module_system.api.social.dto.social_user_resp_dto import SocialUserRespDTO
from module_system.api.social.dto.social_user_unbind_req_dto import SocialUserUnbindReqDTO
from module_system.api.social.social_user_api import SocialUserApi
from module_system.definitions.constants.error_code_constants import (
    ErrorCodeConstants as SystemErrorCodeConstants,
)
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum


@service(interface=MemberSocialUserService)
class MemberSocialUserServiceImpl(MemberSocialUserService):
    """App 端会员浏览器社交账号绑定与解绑业务实现。"""

    _WECHAT_SOCIAL_TYPES = frozenset(
        {
            SocialTypeEnum.WECHAT_MP.code,
            SocialTypeEnum.WECHAT_OPEN.code,
            SocialTypeEnum.WECHAT_MINI_PROGRAM.code,
        }
    )

    social_user_api: SocialUserApi = Inject()
    member_identity_service: MemberIdentityService = Inject()
    member_user_mapper: MemberUserMapper = Inject()

    @override
    @transactional
    async def bind_social_user(self, user_id: int, req_vo: AppSocialUserBindReqVO) -> str:
        """锁会员行并在同事务内调用 SocialUserApi 绑定社交账号与同步维护 member_identity。"""
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        openid = await self.social_user_api.bind_social_user(
            SocialUserBindReqDTO(
                user_id=user_id,
                user_type=UserTypeEnum.MEMBER.code,
                type=req_vo.type,
                code=req_vo.code,
                state=req_vo.state,
            )
        )
        identity_type = self._resolve_identity_type(req_vo.type)
        await self.member_identity_service.replace_user_identity(
            user_id,
            identity_type,
            f"{req_vo.type}:{openid}",
            verified=True,
            extra={"social_type": req_vo.type, "openid": openid},
            identifier_prefix=f"{req_vo.type}:",
        )
        return openid

    @override
    @transactional
    async def unbind_social_user(self, user_id: int, req_vo: AppSocialUserUnbindReqVO) -> None:
        """锁会员行并在核对权威绑定与本地身份归属后，同事务解绑双方记录。"""
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)

        bound = await self.social_user_api.get_social_user_by_user_id(
            UserTypeEnum.MEMBER.code, user_id, req_vo.type
        )
        if (
            bound is None
            or bound.openid != req_vo.openid
            or (bound.user_id is not None and bound.user_id != user_id)
        ):
            raise ServiceException(SystemErrorCodeConstants.SOCIAL_USER_NOT_FOUND)

        identity_type = self._resolve_identity_type(req_vo.type)
        identifier = f"{req_vo.type}:{req_vo.openid}"
        existing = await self.member_identity_service.get_identity(
            MemberIdentityQueryBO(identity_type=identity_type, identifier=identifier)
        )
        if existing is None:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="社交绑定与本地身份凭证不一致，缺少对应本地身份记录",
                message_key="member.identity.missing_local_identity",
            )
        if existing.user_id != user_id:
            raise ServiceException(ErrorCodeConstants.IDENTITY_USER_MISMATCH)

        await self.social_user_api.unbind_social_user(
            SocialUserUnbindReqDTO(
                user_id=user_id,
                user_type=UserTypeEnum.MEMBER.code,
                social_type=req_vo.type,
                openid=req_vo.openid,
            )
        )
        await self.member_identity_service.unbind_identity(
            MemberIdentityUnbindBO(
                user_id=user_id,
                identity_type=identity_type,
                identifier=identifier,
            )
        )

    @override
    async def get_social_user(self, user_id: int, social_type: int) -> SocialUserRespDTO | None:
        """查询当前会员在指定社交平台的绑定信息，未绑定返回 None。"""
        return await self.social_user_api.get_social_user_by_user_id(
            UserTypeEnum.MEMBER.code, user_id, social_type
        )

    @classmethod
    def _resolve_identity_type(cls, social_type: int) -> int:
        return (
            MemberIdentityTypeEnum.WECHAT.code
            if social_type in cls._WECHAT_SOCIAL_TYPES
            else MemberIdentityTypeEnum.SOCIAL.code
        )

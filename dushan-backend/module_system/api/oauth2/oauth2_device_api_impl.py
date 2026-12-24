from __future__ import annotations

from typing import override

from framework.common.enums import UserTypeEnum
from framework.starter_di.public import Inject, service
from framework.starter_security.public import LoginSession
from module_system.api.oauth2.dto.oauth2_online_device_dto import OAuth2OnlineDeviceDTO
from module_system.api.oauth2.oauth2_device_api import OAuth2DeviceApi
from module_system.service.oauth2.oauth2_token_service import OAuth2TokenService
from module_system.service.user.user_profile_service import UserProfileService


@service(interface=OAuth2DeviceApi)
class OAuth2DeviceApiImpl(OAuth2DeviceApi):
    """OAuth2 在线设备管理跨模块 API 实现，委托共用在线设备服务方法。"""

    user_profile_service: UserProfileService = Inject()
    oauth2_token_service: OAuth2TokenService = Inject()

    @override
    async def get_user_online_devices(
        self, session: LoginSession, user_type: UserTypeEnum
    ) -> list[OAuth2OnlineDeviceDTO]:
        """按用户编号与用户类型聚合查询在线设备列表。"""
        return await self.user_profile_service.get_online_device_list(session, user_type)

    @override
    async def kickout_online_device(
        self, token_id: int, current_user_id: int, user_type: UserTypeEnum
    ) -> None:
        """校验目标会话归属指定用户与用户类型，并撤销该设备全部在线会话。"""
        await self.user_profile_service.kickout_user_online_device(
            token_id, current_user_id, user_type
        )

    @override
    async def kickout_other_devices(self, session: LoginSession, user_type: UserTypeEnum) -> None:
        """从已认证会话取得账号和保留的会话族，不按设备分组。"""
        await self.oauth2_token_service.revoke_other_families(
            int(session.account_id), user_type.code, session.family_id
        )

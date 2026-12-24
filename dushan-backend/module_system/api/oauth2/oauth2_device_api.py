from __future__ import annotations

from typing import Protocol, runtime_checkable

from framework.common.enums import UserTypeEnum
from framework.starter_security.public import LoginSession
from module_system.api.oauth2.dto.oauth2_online_device_dto import OAuth2OnlineDeviceDTO


@runtime_checkable
class OAuth2DeviceApi(Protocol):
    """OAuth2 在线设备管理跨模块 API。"""

    async def get_user_online_devices(
        self, session: LoginSession, user_type: UserTypeEnum
    ) -> list[OAuth2OnlineDeviceDTO]:
        """按用户编号与用户类型聚合查询在线设备列表。"""
        ...

    async def kickout_online_device(
        self, token_id: int, current_user_id: int, user_type: UserTypeEnum
    ) -> None:
        """校验目标会话归属指定用户与用户类型，并撤销该设备全部在线会话。"""
        ...

    async def kickout_other_devices(self, session: LoginSession, user_type: UserTypeEnum) -> None:
        """保留当前登录会话族，撤销该账号其他活跃或可续期的会话族。"""
        ...

from __future__ import annotations

from datetime import datetime, timezone
from typing import override

from framework.common.dates import DateUtils
from framework.common.enums import UserTypeEnum
from framework.common.exception import ServiceException
from framework.starter_database.public import (
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_security.public import (
    LoginSession,
)
from module_system.api.oauth2.dto.oauth2_online_device_dto import OAuth2OnlineDeviceDTO
from module_system.controller.admin.user.vo.profile.profile_online_device_vo import (
    ProfileOnlineDeviceVO,
)
from module_system.controller.admin.user.vo.profile.user_profile_update_req_vo import (
    UserProfileUpdateReqVO,
)
from module_system.dal.dataobject.user.admin_user_profile_do import AdminUserProfileDO
from module_system.dal.mapper.oauth2.oauth2_access_token_mapper import OAuth2AccessTokenMapper
from module_system.dal.mapper.user.admin_user_profile_mapper import AdminUserProfileMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.auth.auth_admin_auth_service import AuthAdminAuthService
from module_system.service.oauth2.oauth2_token_service import OAuth2TokenService
from module_system.service.user.user_profile_service import UserProfileService
from module_system.util.user_agent.user_agent_utils import UserAgentUtils


@service(interface=UserProfileService)
class UserProfileServiceImpl(UserProfileService):
    admin_user_profile_mapper: AdminUserProfileMapper = Inject()
    oauth2_token_service: OAuth2TokenService = Inject()
    admin_auth_service: AuthAdminAuthService = Inject()
    date_utils: DateUtils = Inject()

    @override
    async def get_user_profile(self, user_id: int) -> AdminUserProfileDO | None:
        return await self.admin_user_profile_mapper.select_by_user_id(user_id)

    @override
    @transactional
    async def create_or_update_profile(self, user_id: int, req_vo: UserProfileUpdateReqVO) -> None:
        """按详情字段白名单保存资料，显式空值清空已有内容。"""
        values = req_vo.to_write_dict(
            fields={
                "bio",
                "tags",
                "address",
                "skills",
                "work_scope",
                "expertise",
                "communication_style",
            }
        )
        if not values:
            return
        profile_do = AdminUserProfileDO(user_id=user_id, **values)
        existing_profile = await self.get_user_profile(user_id)
        if existing_profile:
            profile_do.id = existing_profile.id
            await self.admin_user_profile_mapper.update_by_id(profile_do)
        else:
            await self.admin_user_profile_mapper.insert(profile_do)

    tokens: OAuth2AccessTokenMapper = Inject()

    @staticmethod
    def _is_token_online(token, now: datetime) -> bool:
        return not token.revoked and token.expires_time > now

    @override
    async def get_online_device_list(
        self, session: LoginSession, user_type: UserTypeEnum
    ) -> list[OAuth2OnlineDeviceDTO]:
        """按用户编号与用户类型聚合当前可续期或活跃的在线设备列表。"""
        rows = await self.oauth2_token_service.get_active_access_tokens_by_user_id(
            int(session.account_id), user_type.code
        )
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        digest = session.token_digest
        seen_family_ids: set[str] = set()
        groups: dict[tuple[str, str, str], list[tuple]] = {}
        ordered_rows = sorted(rows, key=lambda item: (item.create_time, item.id), reverse=True)
        for row in ordered_rows:
            if row.family_id in seen_family_ids:
                continue
            seen_family_ids.add(row.family_id)
            info = row.user_info
            parsed = UserAgentUtils.parse_user_agent_info(info.get("user_agent"))
            groups.setdefault(parsed.device_key, []).append((row, info, parsed))

        devices: list[tuple[bool, datetime, int, OAuth2OnlineDeviceDTO]] = []
        for entries in groups.values():
            latest_row, latest_info, latest_parsed = entries[0]
            online_row = next(
                (row for row, _, _ in entries if self._is_token_online(row, now)),
                None,
            )
            selected_row = latest_row if online_row is None else online_row
            is_current = any(row.token_digest == digest for row, _, _ in entries)
            devices.append(
                (
                    is_current,
                    latest_row.create_time,
                    latest_row.id,
                    OAuth2OnlineDeviceDTO(
                        token_id=selected_row.id,
                        device_name=latest_parsed.device_name,
                        ip_address=latest_info.get("ipaddr"),
                        login_location=latest_info.get("login_location"),
                        browser=latest_parsed.browser or None,
                        os=latest_parsed.os or None,
                        login_time=latest_row.create_time,
                        online=True,
                        is_current=is_current,
                    ),
                )
            )
        devices.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        return [item[3] for item in devices]

    @override
    async def get_user_online_devices(
        self, session: LoginSession, user_type: UserTypeEnum
    ) -> list[ProfileOnlineDeviceVO]:
        """查询管理端个人中心在线设备列表。"""
        devices = await self.get_online_device_list(session, user_type)
        return [ProfileOnlineDeviceVO.model_validate(device) for device in devices]

    @override
    async def kickout_user_online_device(
        self, token_id: int, current_user_id: int, user_type: UserTypeEnum
    ) -> None:
        """校验目标会话归属指定用户与用户类型，并在单事务内撤销该设备全部可续期或活跃会话族。"""
        token = await self.tokens.select_by_id(token_id)
        if token is None or token.user_id != current_user_id or token.user_type != user_type.code:
            raise ServiceException(ErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER)
        target_key = UserAgentUtils.parse_user_agent_info(
            token.user_info.get("user_agent")
        ).device_key
        rows = await self.oauth2_token_service.get_active_access_tokens_by_user_id(
            current_user_id, user_type.code
        )
        family_ids = {token.family_id}
        for row in rows:
            if (
                UserAgentUtils.parse_user_agent_info(row.user_info.get("user_agent")).device_key
                == target_key
            ):
                family_ids.add(row.family_id)
        revoked_count = await self.oauth2_token_service.revoke_active_families(
            current_user_id, user_type.code, family_ids
        )
        if revoked_count == 0:
            raise ServiceException(ErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER)

    @override
    async def kickout_online_device(self, token_id: int, current_user_id: int) -> None:
        """撤销当前管理员指定设备的全部在线会话。"""
        await self.kickout_user_online_device(token_id, current_user_id, UserTypeEnum.ADMIN)

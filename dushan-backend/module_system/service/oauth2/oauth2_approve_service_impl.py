from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Collection, override

from framework.common.dates import DateUtils
from framework.common.exception import IllegalArgumentException, ServiceException
from framework.starter_database.public import (
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from module_system.api.oauth2.dto.oauth2_client_dto import OAuth2ClientDTO
from module_system.config.system_settings import SystemSettings
from module_system.dal.dataobject.oauth2.oauth2_approve_do import OAuth2ApproveDO
from module_system.dal.mapper.oauth2.oauth2_approve_mapper import OAuth2ApproveMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.oauth2.oauth2_approve_service import OAuth2ApproveService
from module_system.service.oauth2.oauth2_client_service import OAuth2ClientService
from module_system.util.oauth2.oauth2_utils import OAuth2Utils


@service(interface=OAuth2ApproveService)
class OAuth2ApproveServiceImpl(OAuth2ApproveService):
    settings: SystemSettings = Inject()
    "OAuth2 授权批准服务实现类"
    approve_mapper: OAuth2ApproveMapper = Inject()
    client_service: OAuth2ClientService = Inject()
    date_utils: DateUtils = Inject()

    async def _validate_client_for_subject(
        self, client_id: str, user_type: int, scopes: Collection[str]
    ) -> OAuth2ClientDTO:
        client_dto: OAuth2ClientDTO = await self.client_service.validate_client(
            client_id, scopes=scopes
        )
        if not OAuth2Utils.is_client_user_type_compatible(client_dto.user_type, user_type):
            raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_CLIENT_USER_TYPE_MISMATCH)
        return client_dto

    @override
    async def check_for_pre_approval(
        self, user_id: int, user_type: int, client_id: str, requested_scopes: Collection[str]
    ) -> bool:
        requested_scopes_list = list(requested_scopes)
        client_dto = await self._validate_client_for_subject(
            client_id, user_type, requested_scopes_list
        )
        if not requested_scopes_list:
            return not client_dto.scopes
        auto_approve_scopes = (
            set() if client_dto.auto_approve_scopes is None else set(client_dto.auto_approve_scopes)
        )
        if auto_approve_scopes.issuperset(requested_scopes_list):
            return await self._auto_approve_in_transaction(
                user_id, user_type, client_id, requested_scopes_list
            )
        approve_list = await self._get_approve_list_for_client(user_id, user_type, client_dto)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        approved_scopes = {a.scope for a in approve_list if a.approved and (a.expires_time > now)}
        return all(scope in approved_scopes for scope in requested_scopes_list)

    @transactional
    async def _auto_approve_in_transaction(
        self,
        user_id: int,
        user_type: int,
        client_id: str,
        requested_scopes_list: list[str],
    ) -> bool:
        client_dto = await self._validate_client_for_subject(
            client_id, user_type, requested_scopes_list
        )
        auto_approve_scopes = (
            set() if client_dto.auto_approve_scopes is None else set(client_dto.auto_approve_scopes)
        )
        if auto_approve_scopes.issuperset(requested_scopes_list):
            expire_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(
                seconds=self.settings.approve_expire_seconds
            )
            for scope in requested_scopes_list:
                await self._save_approve_for_client(
                    user_id, user_type, client_dto, scope, True, expire_time
                )
            return True
        approve_list = await self._get_approve_list_for_client(user_id, user_type, client_dto)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        approved_scopes = {a.scope for a in approve_list if a.approved and (a.expires_time > now)}
        return all(scope in approved_scopes for scope in requested_scopes_list)

    @override
    @transactional
    async def update_after_approval(
        self, user_id: int, user_type: int, client_id: str, requested_scopes: dict[str, bool]
    ) -> bool:
        for scope, approved in requested_scopes.items():
            if not isinstance(scope, str) or not scope.strip() or type(approved) is not bool:
                raise IllegalArgumentException(
                    msg="授权范围决定必须为非空字符串到布尔值",
                    message_key="system.oauth2_grant.decision_format",
                )
        client_dto = await self._validate_client_for_subject(
            client_id, user_type, requested_scopes.keys()
        )
        if not requested_scopes:
            return not client_dto.scopes
        timeout = self.settings.approve_expire_seconds
        expire_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=timeout)
        success = False
        for scope, approved in requested_scopes.items():
            if approved:
                success = True
            await self._save_approve_for_client(
                user_id, user_type, client_dto, scope, approved, expire_time
            )
        return success

    @override
    async def get_approve_list(
        self, user_id: int, user_type: int, client_id: str
    ) -> list[OAuth2ApproveDO]:
        client_dto = await self._validate_client_for_subject(client_id, user_type, ())
        return await self._get_approve_list_for_client(user_id, user_type, client_dto)

    async def _get_approve_list_for_client(
        self, user_id: int, user_type: int, client_dto: OAuth2ClientDTO
    ) -> list[OAuth2ApproveDO]:
        approves = (
            await self.approve_mapper.select_list_by_user_id_and_user_type_and_client_record_id(
                user_id, user_type, client_dto.id, client_dto.client_id
            )
        )
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        allowed_scopes = set(client_dto.scopes)
        return [a for a in approves if a.expires_time > now and a.scope in allowed_scopes]

    @override
    @transactional
    async def save_approve(
        self,
        user_id: int,
        user_type: int,
        client_id: str,
        scope: str,
        approved: bool,
        expire_time: datetime,
    ) -> None:
        if not isinstance(scope, str) or not scope.strip() or type(approved) is not bool:
            raise IllegalArgumentException(
                msg="授权范围决定必须为非空字符串到布尔值",
                message_key="system.oauth2_grant.decision_format",
            )
        client_dto = await self._validate_client_for_subject(client_id, user_type, (scope,))
        await self._save_approve_for_client(
            user_id, user_type, client_dto, scope, approved, expire_time
        )

    async def _save_approve_for_client(
        self,
        user_id: int,
        user_type: int,
        client_dto: OAuth2ClientDTO,
        scope: str,
        approved: bool,
        expire_time: datetime,
    ) -> None:
        approve = OAuth2ApproveDO(
            user_id=user_id,
            user_type=user_type,
            client_record_id=client_dto.id,
            client_id=client_dto.client_id,
            scope=scope,
            approved=approved,
            expires_time=expire_time,
        )
        updated = await self.approve_mapper.update(approve)
        if updated == 0:
            await self.approve_mapper.insert(approve)

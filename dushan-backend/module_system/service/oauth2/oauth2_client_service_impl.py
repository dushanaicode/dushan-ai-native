from __future__ import annotations

import hmac
from typing import Collection, override

from sqlalchemy import select

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageResult
from framework.starter_cache.public import CacheHandler, cache
from framework.starter_database.public import (
    SessionProvider,
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from module_system.api.oauth2.dto.oauth2_client_dto import OAuth2ClientDTO
from module_system.controller.admin.oauth2.vo.client.oauth2_client_page_req_vo import (
    OAuth2ClientPageReqVO,
)
from module_system.controller.admin.oauth2.vo.client.oauth2_client_save_req_vo import (
    OAuth2ClientSaveReqVO,
)
from module_system.controller.admin.oauth2.vo.client.oauth2_client_update_req_vo import (
    OAuth2ClientUpdateReqVO,
)
from module_system.dal.cache.oauth2.oauth2_access_token_redis_dao import OAuth2AccessTokenRedisDAO
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
from module_system.dal.mapper.oauth2.oauth2_access_token_mapper import OAuth2AccessTokenMapper
from module_system.dal.mapper.oauth2.oauth2_approve_mapper import OAuth2ApproveMapper
from module_system.dal.mapper.oauth2.oauth2_client_mapper import OAuth2ClientMapper
from module_system.dal.mapper.oauth2.oauth2_code_mapper import OAuth2CodeMapper
from module_system.dal.mapper.oauth2.oauth2_refresh_token_mapper import OAuth2RefreshTokenMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.oauth2.oauth2_client_service import OAuth2ClientService
from module_system.util.oauth2.oauth2_utils import OAuth2Utils


@service(interface=OAuth2ClientService)
class OAuth2ClientServiceImpl(OAuth2ClientService):
    cache_handler: CacheHandler = Inject()
    database: SessionProvider = Inject()
    "OAuth2 客户端服务实现类"
    oauth2_client_mapper: OAuth2ClientMapper = Inject()
    oauth2_approve_mapper: OAuth2ApproveMapper = Inject()
    oauth2_code_mapper: OAuth2CodeMapper = Inject()
    oauth2_refresh_token_mapper: OAuth2RefreshTokenMapper = Inject()
    oauth2_access_token_mapper: OAuth2AccessTokenMapper = Inject()
    oauth2_token_cache: OAuth2AccessTokenRedisDAO = Inject()
    default_ttl: int = 3600

    @override
    @transactional
    async def create_oauth2_client(self, create_vo: OAuth2ClientSaveReqVO) -> int:
        if create_vo.id is not None:
            raise IllegalArgumentException(
                msg="新增 OAuth2 客户端不能指定编号", message_key="system.oauth2_client.create_id"
            )
        await self._validate_client_id_unique(None, create_vo.client_id)
        client = OAuth2ClientDO(
            **create_vo.to_write_dict(
                fields={
                    "id",
                    "client_id",
                    "secret",
                    "name",
                    "logo",
                    "description",
                    "status",
                    "user_type",
                    "access_token_validity_seconds",
                    "refresh_token_validity_seconds",
                    "redirect_uris",
                    "authorized_grant_types",
                    "scopes",
                    "auto_approve_scopes",
                    "authorities",
                    "resource_ids",
                    "additional_information",
                },
                exclude_unset=False,
            )
        )
        await self.oauth2_client_mapper.insert(client)
        return client.id

    @override
    @transactional
    async def update_oauth2_client(self, update_vo: OAuth2ClientUpdateReqVO) -> None:
        expected_revision = update_vo.credential_revision
        client_in_db = await self._lock_exists(update_vo.id)
        if client_in_db.credential_revision != expected_revision:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="OAuth2 客户端配置已变更，请刷新后重试",
                message_key="system.oauth2_client.config_changed",
            )
        await self._validate_client_id_unique(update_vo.id, update_vo.client_id)

        old_id = client_in_db.id
        old_client_id = client_in_db.client_id
        old_secret = client_in_db.secret
        old_user_type = client_in_db.user_type
        old_scopes = set(client_in_db.scopes)
        old_grants = set(client_in_db.authorized_grant_types)

        final_secret = old_secret if update_vo.secret is None else update_vo.secret
        update_obj = OAuth2ClientDO(
            id=old_id,
            client_id=update_vo.client_id,
            secret=final_secret,
            name=update_vo.name,
            logo=update_vo.logo,
            status=update_vo.status,
            user_type=update_vo.user_type,
            access_token_validity_seconds=update_vo.access_token_validity_seconds,
            refresh_token_validity_seconds=update_vo.refresh_token_validity_seconds,
            redirect_uris=update_vo.redirect_uris,
            authorized_grant_types=update_vo.authorized_grant_types,
            scopes=update_vo.scopes,
            auto_approve_scopes=update_vo.auto_approve_scopes,
            authorities=update_vo.authorities,
            resource_ids=update_vo.resource_ids,
            **update_vo.to_write_dict(fields={"description", "additional_information"}),
        )

        renamed = old_client_id != update_obj.client_id
        disabled = update_obj.status == StatusEnum.DISABLE.code
        secret_rotated = update_obj.secret != old_secret
        new_scopes = set(update_obj.scopes)
        removed_scopes = old_scopes - new_scopes
        removed_grants = old_grants - set(update_obj.authorized_grant_types)
        user_type_changed = old_user_type != update_obj.user_type
        incompatible_user_types = (
            {
                member.code
                for member in UserTypeEnum
                if not OAuth2Utils.is_client_user_type_compatible(update_obj.user_type, member.code)
            }
            if user_type_changed
            else set()
        )

        updated_rows = await self.oauth2_client_mapper.update_by_condition(
            {"credential_revision": OAuth2ClientDO.credential_revision + 1},
            OAuth2ClientDO.id == update_obj.id,
            OAuth2ClientDO.credential_revision == expected_revision,
        )
        if updated_rows != 1:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="OAuth2 客户端配置已变更，请刷新后重试",
                message_key="system.oauth2_client.config_changed",
            )
        await self.oauth2_client_mapper.update_by_id(update_obj)
        self.database.after_commit(
            lambda: self.cache_handler.delete_all(SystemCacheKeyConstants.OAUTH_CLIENT),
            required=True,
            name="system-cache",
        )

        if renamed or disabled or secret_rotated or removed_grants:
            await self._revoke_all_clients_sessions([old_client_id])
        elif incompatible_user_types or removed_scopes:
            await self._revoke_filtered_client_sessions(
                old_client_id,
                incompatible_user_types=incompatible_user_types,
                removed_scopes=removed_scopes,
                new_scopes=new_scopes,
            )

        if renamed or disabled:
            await self.oauth2_approve_mapper.delete_by_client_record_id(old_id)
        else:
            if incompatible_user_types:
                await self.oauth2_approve_mapper.delete_by_client_record_id_and_user_types(
                    old_id, incompatible_user_types
                )
            if removed_scopes:
                await self.oauth2_approve_mapper.delete_by_client_record_id_and_scopes(
                    old_id, removed_scopes
                )

    @override
    @transactional
    async def update_status(self, client_id: int, status: int) -> None:
        """更新OAuth2客户端状态"""
        self.database.after_commit(
            lambda: self.cache_handler.delete_all(SystemCacheKeyConstants.OAUTH_CLIENT),
            required=True,
            name="system-cache",
        )
        client_in_db = await self._lock_exists(client_id)
        update_obj = OAuth2ClientDO(id=client_id, status=status)
        await self.oauth2_client_mapper.update_by_id(update_obj)
        await self.oauth2_client_mapper.update_by_condition(
            {"credential_revision": OAuth2ClientDO.credential_revision + 1},
            OAuth2ClientDO.id == update_obj.id,
        )
        if status == StatusEnum.DISABLE.code:
            await self._revoke_all_clients_sessions([client_in_db.client_id])
            await self.oauth2_approve_mapper.delete_by_client_record_id(client_in_db.id)

    @override
    @transactional
    async def delete_oauth2_client(self, client_id: int) -> None:
        self.database.after_commit(
            lambda: self.cache_handler.delete_all(SystemCacheKeyConstants.OAUTH_CLIENT),
            required=True,
            name="system-cache",
        )
        client_in_db = await self._lock_exists(client_id)
        await self._revoke_all_clients_sessions([client_in_db.client_id])
        await self.oauth2_approve_mapper.delete_by_client_record_id(client_in_db.id)
        await self.oauth2_client_mapper.delete_by_id(client_id)

    @override
    @transactional
    async def delete_oauth2_client_batch(self, ids: list[int]) -> int:
        self.database.after_commit(
            lambda: self.cache_handler.delete_all(SystemCacheKeyConstants.OAUTH_CLIENT),
            required=True,
            name="system-cache",
        )
        clients = await self.oauth2_client_mapper.select_by_ids_for_update(ids)
        if len(clients) != len(ids):
            raise ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_NOT_EXISTS)
        await self._revoke_all_clients_sessions([client.client_id for client in clients])
        await self.oauth2_approve_mapper.delete_by_client_record_ids(
            [client.id for client in clients]
        )
        return await self.oauth2_client_mapper.delete_by_ids(ids)

    @override
    async def get_oauth2_client(self, id: int) -> OAuth2ClientDO | None:
        return (
            await self.oauth2_client_mapper.read_from_primary(
                select(OAuth2ClientDO).where(OAuth2ClientDO.id == id)
            )
        ).scalar_one_or_none()

    @override
    @cache(
        SystemCacheKeyConstants.OAUTH_CLIENT,
        key="client:{{client_id}}",
        ttl_seconds=default_ttl,
        unless=lambda result, *_, **__: not result is not None,
    )
    async def get_oauth2_client_from_cache(self, client_id: str) -> OAuth2ClientDTO | None:
        return await self.oauth2_client_mapper.select_details_dto_by_client_id(client_id)

    @override
    async def get_oauth2_client_page(
        self, page_vo: OAuth2ClientPageReqVO
    ) -> PageResult[OAuth2ClientDO]:
        return await self.oauth2_client_mapper.select_page(page_vo)

    @override
    async def validate_client(
        self,
        client_id: str,
        client_secret: str | None = None,
        grant_type: str | None = None,
        scopes: Collection[str] | None = None,
        redirect_uri: str | None = None,
    ) -> OAuth2ClientDTO:
        row = await self.oauth2_client_mapper.select_by_client_id_for_validation(client_id)
        if row is None:
            raise ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_NOT_EXISTS)
        if row.authorized_grant_types is None:
            raise ValueError("OAuth2 客户端缺少授权类型配置")
        client_dto = OAuth2ClientDTO.model_validate(row)
        if client_dto.status == StatusEnum.DISABLE.code:
            raise ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_DISABLE)
        if client_secret is not None and not hmac.compare_digest(client_secret, client_dto.secret):
            raise ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_CLIENT_SECRET_ERROR)
        if grant_type is not None and grant_type not in client_dto.authorized_grant_types:
            raise ServiceException(
                ErrorCodeConstants.OAUTH2_CLIENT_AUTHORIZED_GRANT_TYPE_NOT_EXISTS
            )
        if scopes and not set(scopes).issubset(client_dto.scopes):
            raise ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_SCOPE_OVER)
        if redirect_uri is not None and redirect_uri not in client_dto.redirect_uris:
            raise ServiceException(
                ErrorCodeConstants.OAUTH2_CLIENT_REDIRECT_URI_NOT_MATCH, msg=redirect_uri
            )
        return client_dto

    async def _revoke_all_clients_sessions(self, client_ids: Collection[str]) -> None:
        unique_ids = sorted(set(client_ids))
        if not unique_ids:
            return
        await self.oauth2_code_mapper.consume_unconsumed_by_client_ids(unique_ids)
        refresh_rows = await self.oauth2_refresh_token_mapper.select_active_by_client_ids(
            unique_ids
        )
        access_rows = await self.oauth2_access_token_mapper.select_active_by_client_ids(unique_ids)
        family_ids = {row.family_id for row in refresh_rows} | {
            row.family_id for row in access_rows
        }
        await self._revoke_families(family_ids)

    async def _revoke_filtered_client_sessions(
        self,
        client_id: str,
        *,
        incompatible_user_types: set[int],
        removed_scopes: set[str],
        new_scopes: set[str],
    ) -> None:
        codes = await self.oauth2_code_mapper.select_unconsumed_by_client_ids([client_id])
        code_ids = [
            code.id
            for code in codes
            if code.user_type in incompatible_user_types
            or (
                removed_scopes
                and code.scopes is not None
                and not set(code.scopes).issubset(new_scopes)
            )
        ]
        if code_ids:
            await self.oauth2_code_mapper.consume_by_ids(code_ids)

        refresh_rows = await self.oauth2_refresh_token_mapper.select_active_by_client_ids(
            [client_id]
        )
        access_rows = await self.oauth2_access_token_mapper.select_active_by_client_ids([client_id])
        family_ids = {
            row.family_id
            for row in (*refresh_rows, *access_rows)
            if row.user_type in incompatible_user_types
            or (
                removed_scopes
                and row.scopes is not None
                and not set(row.scopes).issubset(new_scopes)
            )
        }
        await self._revoke_families(family_ids)

    async def _revoke_families(self, family_ids: set[str]) -> None:
        if not family_ids:
            return
        await self.oauth2_refresh_token_mapper.revoke_by_family_ids(family_ids)
        digests = await self.oauth2_access_token_mapper.select_digests_by_family_ids(family_ids)
        await self.oauth2_access_token_mapper.revoke_by_family_ids(family_ids)
        if digests:
            self.database.after_commit(
                lambda: self.oauth2_token_cache.delete_many(digests),
                required=True,
                name="oauth2-client-revoke",
            )

    async def _validate_exists(self, client_id: int) -> OAuth2ClientDO:
        """校验客户端是否存在"""
        client = await self.oauth2_client_mapper.select_by_id(client_id)
        if client is None:
            raise ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_NOT_EXISTS)
        return client

    async def _lock_exists(self, client_id: int) -> OAuth2ClientDO:
        """在写事务内加锁读取并校验客户端是否存在。"""
        client = await self.oauth2_client_mapper.select_by_id_for_update(client_id)
        if client is None:
            raise ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_NOT_EXISTS)
        return client

    async def _validate_client_id_unique(self, id_: int | None, client_id: str) -> None:
        """校验 Client ID 是否被占用"""
        client = await self.oauth2_client_mapper.select_by_client_id(client_id)
        if client and (id_ is None or client.id != id_):
            raise ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_EXISTS)

from __future__ import annotations

from typing import override

from framework.common.enums import UserTypeEnum
from framework.common.exception import ServiceException
from framework.starter_database.public import (
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_security.public import SecuritySettings
from module_system.api.oauth2.dto.oauth2_access_token_resp_dto import OAuth2AccessTokenRespDTO
from module_system.api.oauth2.dto.oauth2_client_dto import OAuth2ClientDTO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.oauth2.oauth2_grant_type_enum import OAuth2GrantTypeEnum
from module_system.service.auth.auth_admin_auth_service import AuthAdminAuthService
from module_system.service.oauth2.oauth2_client_service import OAuth2ClientService
from module_system.service.oauth2.oauth2_code_service import (
    OAuth2CodeService,
    validate_pkce_challenge,
)
from module_system.service.oauth2.oauth2_grant_service import OAuth2GrantService
from module_system.service.oauth2.oauth2_token_service import OAuth2TokenService
from module_system.service.workload.system_workload_service import SystemWorkloadService
from module_system.util.oauth2.oauth2_utils import OAuth2Utils


@service(interface=OAuth2GrantService)
class OAuth2GrantServiceImpl(OAuth2GrantService):
    """OAuth2 授权服务实现类"""

    oauth2_token_service: OAuth2TokenService = Inject()
    oauth2_code_service: OAuth2CodeService = Inject()
    oauth2_admin_auth_service: AuthAdminAuthService = Inject()
    oauth2_client_service: OAuth2ClientService = Inject()
    workloads: SystemWorkloadService = Inject()
    security_settings: SecuritySettings = Inject()

    @override
    @transactional
    async def grant_implicit(
        self, user_id: int, user_type: int, client_id: str, scopes: list
    ) -> OAuth2AccessTokenRespDTO:
        client = await self.oauth2_client_service.validate_client(
            client_id, grant_type=OAuth2GrantTypeEnum.IMPLICIT.code, scopes=scopes
        )
        if not OAuth2Utils.is_client_user_type_compatible(client.user_type, user_type):
            raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_CLIENT_USER_TYPE_MISMATCH)
        return await self.oauth2_token_service.create_access_token(
            user_id,
            user_type,
            client_id,
            scopes,
            grant_type=OAuth2GrantTypeEnum.IMPLICIT.code,
        )

    @override
    @transactional
    async def grant_authorization_code_for_code(
        self,
        user_id: int,
        user_type: int,
        client_id: str,
        scopes: list,
        redirect_uri: str,
        state: str,
        *,
        code_challenge: str | None = None,
        code_challenge_method: str | None = None,
    ) -> str:
        normalized_challenge, normalized_method = validate_pkce_challenge(
            code_challenge, code_challenge_method
        )
        client = await self.oauth2_client_service.validate_client(
            client_id,
            grant_type=OAuth2GrantTypeEnum.AUTHORIZATION_CODE.code,
            scopes=scopes,
            redirect_uri=redirect_uri,
        )
        if not OAuth2Utils.is_client_user_type_compatible(client.user_type, user_type):
            raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_CLIENT_USER_TYPE_MISMATCH)
        code_do = await self.oauth2_code_service.create_authorization_code(
            user_id,
            user_type,
            client_id,
            scopes,
            redirect_uri,
            state,
            code_challenge=normalized_challenge,
            code_challenge_method=normalized_method,
        )
        return code_do

    @override
    @transactional
    async def grant_authorization_code_for_access_token(
        self,
        client_id: str,
        code: str,
        redirect_uri: str,
        state: str,
        *,
        code_verifier: str | None = None,
    ) -> OAuth2AccessTokenRespDTO:
        client = await self.oauth2_client_service.validate_client(
            client_id,
            grant_type=OAuth2GrantTypeEnum.AUTHORIZATION_CODE.code,
            redirect_uri=redirect_uri,
        )
        code_do = await self.oauth2_code_service.consume_authorization_code(
            code,
            client_id=client_id,
            redirect_uri=redirect_uri,
            state=state,
            code_verifier=code_verifier,
        )
        if not OAuth2Utils.is_client_user_type_compatible(client.user_type, code_do.user_type):
            raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_CLIENT_USER_TYPE_MISMATCH)
        code_scopes = [] if code_do.scopes is None else code_do.scopes
        if code_scopes and not set(code_scopes).issubset(client.scopes):
            raise ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_SCOPE_OVER)
        return await self.oauth2_token_service.create_access_token(
            code_do.user_id,
            code_do.user_type,
            code_do.client_id,
            code_scopes,
            grant_type=OAuth2GrantTypeEnum.AUTHORIZATION_CODE.code,
        )

    @override
    async def grant_password(
        self, username: str, password: str, client_id: str, scopes: list, user_type: int
    ) -> OAuth2AccessTokenRespDTO:
        if user_type != UserTypeEnum.ADMIN.code:
            raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_CLIENT_USER_TYPE_MISMATCH)
        client = await self.oauth2_client_service.validate_client(
            client_id, grant_type=OAuth2GrantTypeEnum.PASSWORD.code, scopes=scopes
        )
        if not OAuth2Utils.is_client_user_type_compatible(client.user_type, user_type):
            raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_CLIENT_USER_TYPE_MISMATCH)
        user: AdminUserDO = await self.oauth2_admin_auth_service.authenticate(username, password)
        if user.must_change_password:
            raise ServiceException(ErrorCodeConstants.AUTH_PASSWORD_CHANGE_REQUIRED)
        return await self.oauth2_token_service.create_access_token(
            user.id,
            UserTypeEnum.ADMIN.code,
            client_id,
            scopes,
            grant_type=OAuth2GrantTypeEnum.PASSWORD.code,
        )

    @override
    async def grant_refresh_token(
        self, refresh_token: str, client_id: str
    ) -> OAuth2AccessTokenRespDTO:
        return await self.oauth2_token_service.refresh_access_token(
            refresh_token, client_id, domain=self.security_settings.default_domain
        )

    @override
    @transactional
    async def grant_client_credentials(
        self, client_id: str, scopes: list
    ) -> OAuth2AccessTokenRespDTO:
        client: OAuth2ClientDTO = await self.oauth2_client_service.validate_client(
            client_id, grant_type=OAuth2GrantTypeEnum.CLIENT_CREDENTIALS.code, scopes=scopes
        )
        if client.user_type != UserTypeEnum.CLIENT.code:
            raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_CLIENT_NOT_CLIENT_TYPE)
        return await self.oauth2_token_service.create_access_token(
            user_id=client.id,
            user_type=UserTypeEnum.CLIENT.code,
            client_id=client_id,
            scopes=scopes,
            grant_type=OAuth2GrantTypeEnum.CLIENT_CREDENTIALS.code,
        )

    @override
    async def revoke_token(self, client_id: str, access_token: str) -> bool:
        domain = self.security_settings.default_domain
        access_token_do = await self.oauth2_token_service.find_access_token(
            access_token, domain=domain
        )
        if not access_token_do or access_token_do.client_id != client_id:
            return False
        async with self.workloads.scope("system.auth.revoke"):
            removed = await self.oauth2_token_service.remove_access_token(
                access_token, domain=domain
            )
        return removed is not None

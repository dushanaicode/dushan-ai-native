from __future__ import annotations

from collections.abc import Collection
from datetime import datetime, timedelta, timezone
from itertools import batched
from typing import override
from uuid import uuid4

from sqlalchemy import select

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import ServiceException
from framework.starter_cache.public import CacheHandler
from framework.starter_database.public import (
    AuthenticationReader,
    SessionProvider,
    transactional,
)
from framework.starter_di.public import (
    ApplicationContext,
    Inject,
    service,
)
from framework.starter_ip.config.ip_settings import IpSettings
from framework.starter_ip.public import IpLocationService
from framework.starter_security.public import (
    LoginSession,
    OpaqueToken,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
    SecuritySettings,
)
from framework.starter_web.public import RequestContext
from framework.starter_websocket.public import WebSocketService
from module_system.api.oauth2.dto.oauth2_access_token_resp_dto import OAuth2AccessTokenRespDTO
from module_system.dal.cache.oauth2.oauth2_access_token_redis_dao import OAuth2AccessTokenRedisDAO
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
from module_system.dal.mapper.auth.system_authentication_mapper import SystemAuthenticationMapper
from module_system.dal.mapper.oauth2.oauth2_access_token_mapper import OAuth2AccessTokenMapper
from module_system.dal.mapper.oauth2.oauth2_refresh_token_mapper import OAuth2RefreshTokenMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.oauth2.oauth2_grant_type_enum import OAuth2GrantTypeEnum
from module_system.service.oauth2.oauth2_client_service import OAuth2ClientService
from module_system.service.oauth2.oauth2_token_service import OAuth2TokenService
from module_system.service.workload.system_workload_service import SystemWorkloadService
from module_system.spi.auth.socket_revocation_provider import SocketRevocationProvider
from module_system.spi.member.member_auth_subject_provider import MemberAuthSubjectProvider
from module_system.util.oauth2.oauth2_utils import OAuth2Utils
from module_system.util.user_agent.user_agent_utils import UserAgentUtils


@service(interface=OAuth2TokenService)
class OAuth2TokenServiceImpl(OAuth2TokenService):
    MEMBER_DOMAIN = "member"

    workloads: SystemWorkloadService = Inject()
    ticket_cache: CacheHandler = Inject()
    websocket: WebSocketService = Inject()
    database: SessionProvider = Inject()
    settings: SecuritySettings = Inject()
    authentication: SystemAuthenticationMapper = Inject()
    clients: OAuth2ClientService = Inject()
    access_tokens: OAuth2AccessTokenMapper = Inject()
    refresh_tokens: OAuth2RefreshTokenMapper = Inject()
    cache: OAuth2AccessTokenRedisDAO = Inject()
    ip_locations: IpLocationService = Inject()
    ip_settings: IpSettings = Inject()

    def _require_domain(self, domain: str) -> str:
        """校验调用方显式指定的认证域已启用。"""
        if domain not in self.settings.domains:
            raise SecurityException(SecurityErrorCodes.CONFIGURATION)
        return domain

    def _domain_for_user_type(self, user_type: int) -> str:
        """按用户类型映射确定性认证域，并校验该域已启用。"""
        if type(user_type) is not int:
            raise SecurityException(SecurityErrorCodes.INVALID)
        if user_type == UserTypeEnum.MEMBER.code:
            domain = self.MEMBER_DOMAIN
        elif user_type in (UserTypeEnum.ADMIN.code, UserTypeEnum.CLIENT.code):
            domain = self.settings.default_domain
        else:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return self._require_domain(domain)

    @staticmethod
    def _member_subject_provider() -> MemberAuthSubjectProvider | None:
        """解析可选的会员认证主体提供者；会员模块未启用时返回 None。"""
        return ApplicationContext.current().container.get_optional(MemberAuthSubjectProvider)

    async def _subject(self, user_id, user_type, client):
        if not OAuth2Utils.is_client_user_type_compatible(client.user_type, user_type):
            raise SecurityException(SecurityErrorCodes.INVALID)
        if user_type == UserTypeEnum.ADMIN.code:
            user = await self.authentication.user_by_id(user_id)
            if user is None or user.status != StatusEnum.ENABLE.code:
                raise SecurityException(SecurityErrorCodes.DISABLED)
            return user.credential_revision, {
                "id": user.id,
                "username": user.username,
                "nickname": user.nickname,
                "avatar": user.avatar,
                "dept_id": user.dept_id,
            }
        if user_type == UserTypeEnum.MEMBER.code:
            provider = self._member_subject_provider()
            if provider is None:
                raise SecurityException(SecurityErrorCodes.INVALID)
            member = await provider.get_subject(user_id)
            if member is None or member.id != user_id:
                raise SecurityException(SecurityErrorCodes.INVALID)
            if member.status != StatusEnum.ENABLE.code:
                raise SecurityException(SecurityErrorCodes.DISABLED)
            return member.credential_revision, {
                "id": member.id,
                "nickname": member.nickname,
                "avatar": member.avatar,
                "mobile": member.mobile,
            }
        if user_type == UserTypeEnum.CLIENT.code and user_id == client.id:
            return client.credential_revision, {}
        raise SecurityException(SecurityErrorCodes.INVALID)

    @override
    @transactional
    async def create_access_token(
        self,
        user_id: int,
        user_type: int,
        client_id: str,
        scopes: list[str],
        *,
        grant_type: str | None = None,
    ) -> OAuth2AccessTokenRespDTO:
        client = await self.clients.validate_client(client_id, grant_type=grant_type, scopes=scopes)
        revision, info = await self._subject(user_id, user_type, client)
        return await self._issue(user_id, user_type, client, scopes, revision, info, uuid4().hex)

    async def _issue(
        self, user_id, user_type, client, scopes, revision, info, family_id, *, refresh_expires=None
    ):
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        token_domain = self._domain_for_user_type(user_type)
        if user_type in (UserTypeEnum.ADMIN.code, UserTypeEnum.MEMBER.code):
            request = RequestContext.current()
            user_agent = request.connection.headers.get("user-agent", "")[:512]
            agent = UserAgentUtils.parse_user_agent_info(user_agent)
            location = (
                await self.ip_locations.lookup(request.client_ip)
                if self.ip_settings.enabled and request.client_ip
                else None
            )
            # 登录与续期均记录当前连接，在线设备不再丢失请求信息。
            info = {
                **info,
                "ipaddr": request.client_ip,
                "login_location": None if location is None else location.location,
                "user_agent": user_agent,
                "browser": agent.browser,
                "os": agent.os,
            }
        access_secret, refresh_secret = OpaqueToken.generate(), OpaqueToken.generate()
        refresh = OAuth2RefreshTokenDO(
            token_digest=OpaqueToken.digest(refresh_secret),
            user_id=user_id,
            user_type=user_type,
            client_id=client.client_id,
            scopes=list(scopes),
            family_id=family_id,
            credential_revision=revision,
            revoked=False,
            consumed_time=None,
            expires_time=now + timedelta(seconds=client.refresh_token_validity_seconds)
            if refresh_expires is None
            else refresh_expires,
            application_id=self.settings.application_id,
            domain=token_domain,
        )
        await self.refresh_tokens.insert(refresh)
        access = OAuth2AccessTokenDO(
            token_digest=OpaqueToken.digest(access_secret),
            refresh_token_id=refresh.id,
            user_id=user_id,
            user_type=user_type,
            user_info=info,
            client_id=client.client_id,
            scopes=list(scopes),
            family_id=family_id,
            credential_revision=revision,
            revoked=False,
            expires_time=now + timedelta(seconds=client.access_token_validity_seconds),
            application_id=self.settings.application_id,
            domain=token_domain,
        )
        await self.access_tokens.insert(access)
        self.database.after_commit(
            lambda: self.cache.cache_token(access), required=True, name="oauth2-cache"
        )
        return OAuth2AccessTokenRespDTO(
            access_token=access_secret,
            refresh_token=refresh_secret,
            user_id=user_id,
            user_type=user_type,
            client_id=client.client_id,
            scopes=list(scopes),
            expires_time=access.expires_time,
            refresh_expires_time=refresh.expires_time,
        )

    def _resolve_refresh_capability(self, client_id: str | None, *, domain: str) -> tuple[str, str]:
        target_domain = self._require_domain(domain)
        if client_id is not None and not client_id.strip():
            raise SecurityException(SecurityErrorCodes.INVALID)
        if target_domain == self.MEMBER_DOMAIN:
            capability = "member.auth"
        elif target_domain == self.settings.default_domain:
            capability = "system.auth"
        else:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return target_domain, capability

    @override
    async def refresh_access_token(
        self, refresh_token: str, client_id: str | None, *, domain: str
    ) -> OAuth2AccessTokenRespDTO:
        target_domain, capability = self._resolve_refresh_capability(client_id, domain=domain)
        if not await self.token_exists(refresh_token, refresh=True, domain=target_domain):
            raise SecurityException(SecurityErrorCodes.INVALID)
        async with self.workloads.scope(capability):
            return await self._refresh_authenticated(refresh_token, client_id, target_domain)

    @override
    async def refresh_session_access_token(
        self,
        refresh_token: str,
        access_token: str,
        client_id: str | None,
        *,
        domain: str,
    ) -> OAuth2AccessTokenRespDTO:
        """核对原访问令牌与刷新令牌属于同一应用、域、客户端、主体与会话族后再执行轮换。"""
        target_domain, capability = self._resolve_refresh_capability(client_id, domain=domain)
        access_digest = OpaqueToken.digest(access_token)
        if not await self.token_exists(refresh_token, refresh=True, domain=target_domain):
            raise SecurityException(SecurityErrorCodes.INVALID)
        if not await self.token_exists(access_token, refresh=False, domain=target_domain):
            raise SecurityException(SecurityErrorCodes.INVALID)
        async with self.workloads.scope(capability):
            return await self._refresh_authenticated(
                refresh_token,
                client_id,
                target_domain,
                access_digest=access_digest,
            )

    @override
    async def token_exists(self, token: str, *, refresh: bool, domain: str) -> bool:
        target_domain = self._require_domain(domain)
        return await AuthenticationReader.token_exists(
            self.database,
            OAuth2RefreshTokenDO if refresh else OAuth2AccessTokenDO,
            token_digest=OpaqueToken.digest(token),
            application_id=self.settings.application_id,
            domain=target_domain,
        )

    async def _refresh_authenticated(
        self,
        refresh_token: str,
        client_id: str | None,
        target_domain: str,
        *,
        access_digest: str | None = None,
    ):
        digest = OpaqueToken.digest(refresh_token)
        target_client_id = client_id
        if target_client_id is None:
            existing = await self.refresh_tokens.select_by_digest(digest)
            if (
                existing is None
                or existing.application_id != self.settings.application_id
                or existing.domain != target_domain
                or not existing.client_id
            ):
                raise SecurityException(SecurityErrorCodes.INVALID)
            target_client_id = existing.client_id
        failure: Exception | None = None
        issued = None
        # 先锁客户端再锁刷新令牌，与客户端变更撤销保持同一加锁顺序；
        # 仅锁定客户端行而不提前抛业务错误，先核对令牌归属、重放与过期再校验客户端配置。
        async with self.database.transaction(propagation="requires_new") as session:
            await session.execute(
                select(OAuth2ClientDO.id)
                .where(OAuth2ClientDO.client_id == target_client_id)
                .with_for_update()
            )
            row = (
                await session.execute(
                    select(OAuth2RefreshTokenDO)
                    .where(
                        OAuth2RefreshTokenDO.token_digest == digest,
                        OAuth2RefreshTokenDO.application_id == self.settings.application_id,
                        OAuth2RefreshTokenDO.domain == target_domain,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            access_row = (
                await self.access_tokens.select_by_digest(access_digest)
                if access_digest is not None and row is not None
                else None
            )
            if (
                row is None
                or not row.client_id
                or row.client_id != target_client_id
                or self._domain_for_user_type(row.user_type) != target_domain
            ):
                failure = SecurityException(SecurityErrorCodes.INVALID)
            elif access_digest is not None and not self._matches_refresh_access_token(
                access_row, row, target_domain=target_domain
            ):
                failure = SecurityException(SecurityErrorCodes.INVALID)
            elif row.revoked or row.consumed_time is not None:
                await self._revoke_family(row.family_id)
                failure = SecurityException(SecurityErrorCodes.REVOKED)
            elif row.expires_time <= datetime.now(timezone.utc).replace(tzinfo=None):
                failure = SecurityException(SecurityErrorCodes.EXPIRED)
            else:
                client = await self.clients.validate_client(
                    row.client_id, grant_type=OAuth2GrantTypeEnum.REFRESH_TOKEN.code
                )
                if not OAuth2Utils.is_client_user_type_compatible(client.user_type, row.user_type):
                    await self._revoke_family(row.family_id)
                    failure = SecurityException(SecurityErrorCodes.INVALID)
                elif row.scopes and not set(row.scopes).issubset(client.scopes):
                    await self._revoke_family(row.family_id)
                    failure = ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_SCOPE_OVER)
                else:
                    revision, info = await self._subject(row.user_id, row.user_type, client)
                    if revision != row.credential_revision:
                        await self._revoke_family(row.family_id)
                        failure = SecurityException(SecurityErrorCodes.CREDENTIALS)
                    else:
                        await self.refresh_tokens.update_by_id(
                            OAuth2RefreshTokenDO(
                                id=row.id,
                                consumed_time=datetime.now(timezone.utc).replace(tzinfo=None),
                            )
                        )
                        await self.access_tokens.update_by_condition(
                            {"revoked": True}, OAuth2AccessTokenDO.family_id == row.family_id
                        )
                        issued = await self._issue(
                            row.user_id,
                            row.user_type,
                            client,
                            [] if row.scopes is None else row.scopes,
                            revision,
                            info,
                            row.family_id,
                            refresh_expires=row.expires_time,
                        )
        if failure is not None:
            raise failure
        return issued

    @override
    async def resolve_session(
        self, token_digest: str, *, application_id: str, domain: str
    ) -> LoginSession | None:
        if application_id != self.settings.application_id or domain not in self.settings.domains:
            return None
        facts = await self.authentication.session_facts(token_digest, application_id, domain)
        if facts is None:
            return None
        if domain == self.MEMBER_DOMAIN:
            if (
                facts["user_type"] != UserTypeEnum.MEMBER.code
                or facts["client_user_type"] != UserTypeEnum.MEMBER.code
            ):
                return None
            provider = self._member_subject_provider()
            if provider is None:
                return None
            member = await provider.get_subject(facts["user_id"])
            if member is None or member.id != facts["user_id"]:
                return None
            account_id = str(facts["user_id"])
            enabled = (
                facts["client_status"] == StatusEnum.ENABLE.code
                and member.status == StatusEnum.ENABLE.code
            )
            return LoginSession(
                application_id=application_id,
                domain=domain,
                token_digest=token_digest,
                session_id=str(facts["id"]),
                family_id=facts["family_id"],
                account_id=account_id,
                realm=SecurityRealm.ACCOUNT,
                expires_at=facts["expires_time"].replace(tzinfo=timezone.utc),
                revoked=facts["revoked"],
                account_enabled=enabled,
                credential_revision=facts["credential_revision"],
                current_credential_revision=member.credential_revision,
                authorization_revision=f"member:{member.credential_revision}",
                scopes=frozenset(facts["scopes"] or []),
                dept_id=None,
            )
        if domain != self.settings.default_domain:
            return None
        admin = facts["user_type"] == UserTypeEnum.ADMIN.code
        client = facts["user_type"] == UserTypeEnum.CLIENT.code
        if not admin and not client:
            return None
        if not OAuth2Utils.is_client_user_type_compatible(
            facts["client_user_type"], facts["user_type"]
        ):
            return None
        if admin and facts["current_user_credential_revision"] is None:
            return None
        if client and facts["client_record_id"] != facts["user_id"]:
            return None
        account_id = str(facts["user_id"]) if admin else f"client:{facts['user_id']}"
        enabled = facts["client_status"] == StatusEnum.ENABLE.code and (
            facts["account_status"] == StatusEnum.ENABLE.code if admin else True
        )
        current_revision = (
            facts["current_user_credential_revision"]
            if admin
            else facts["current_client_credential_revision"]
        )
        global_revision = facts["global_revision"]
        if global_revision is None:
            raise ValueError("认证会话缺少全局授权版本")
        subject_authorization_revision = (
            facts["user_authorization_revision"] if admin else current_revision
        )
        if subject_authorization_revision is None:
            raise ValueError("认证会话缺少主体授权版本")
        return LoginSession(
            application_id=application_id,
            domain=domain,
            token_digest=token_digest,
            session_id=str(facts["id"]),
            family_id=facts["family_id"],
            account_id=account_id,
            realm=SecurityRealm.ACCOUNT if admin else SecurityRealm.CLIENT,
            expires_at=facts["expires_time"].replace(tzinfo=timezone.utc),
            revoked=facts["revoked"],
            account_enabled=enabled,
            credential_revision=facts["credential_revision"],
            current_credential_revision=current_revision,
            authorization_revision=f"{global_revision}:{subject_authorization_revision}",
            scopes=frozenset() if facts["scopes"] is None else frozenset(facts["scopes"]),
            dept_id=str(facts["account_dept_id"])
            if admin and facts["account_dept_id"] is not None
            else None,
        )

    async def _validated(self, token: str, *, domain: str):
        target_domain = self._require_domain(domain)
        identity = await self.resolve_session(
            OpaqueToken.digest(token),
            application_id=self.settings.application_id,
            domain=target_domain,
        )
        if identity is None:
            raise SecurityException(SecurityErrorCodes.INVALID)
        if identity.revoked:
            raise SecurityException(SecurityErrorCodes.REVOKED)
        if not identity.account_enabled:
            raise SecurityException(SecurityErrorCodes.DISABLED)
        if identity.expires_at <= datetime.now(timezone.utc):
            raise SecurityException(SecurityErrorCodes.EXPIRED)
        if identity.credential_revision != identity.current_credential_revision:
            raise SecurityException(SecurityErrorCodes.CREDENTIALS)
        return identity

    @override
    async def check_access_token(self, access_token: str, *, domain: str) -> OAuth2AccessTokenDO:
        identity = await self._validated(access_token, domain=domain)
        facts = await self.authentication.session_facts(
            identity.token_digest, identity.application_id, identity.domain
        )
        if facts is None or facts["revoked"]:
            raise SecurityException(SecurityErrorCodes.REVOKED)
        return OAuth2AccessTokenDO(
            **{column.key: facts[column.key] for column in OAuth2AccessTokenDO.__table__.c}
        )

    @override
    async def get_access_token(
        self, access_token: str, *, domain: str
    ) -> OAuth2AccessTokenDO | None:
        try:
            return await self.check_access_token(access_token, domain=domain)
        except SecurityException as error:
            if error.is_authentication_error:
                return None
            raise

    @override
    async def find_access_token(
        self, access_token: str, *, domain: str
    ) -> OAuth2AccessTokenDO | None:
        target_domain = self._require_domain(domain)
        try:
            digest = OpaqueToken.digest(access_token)
        except SecurityException as error:
            if error.is_authentication_error:
                return None
            raise
        facts = await self.authentication.session_facts(
            digest,
            self.settings.application_id,
            target_domain,
        )
        if facts is None:
            return None
        return OAuth2AccessTokenDO(
            **{column.key: facts[column.key] for column in OAuth2AccessTokenDO.__table__.c}
        )

    @transactional
    async def _revoke_family(self, family_id: str):
        await self.refresh_tokens.revoke_family(family_id)
        rows = await self.access_tokens.select_list(OAuth2AccessTokenDO.family_id == family_id)
        await self.access_tokens.update_by_condition(
            {"revoked": True}, OAuth2AccessTokenDO.family_id == family_id
        )
        identifiers = [row.token_digest for row in rows]
        self.database.after_commit(
            lambda: self.cache.delete_many(identifiers), required=True, name="oauth2-revoke"
        )
        self.database.after_commit(
            lambda: self._notify_revocation(family_id), required=True, name="oauth2-revoke-ws"
        )

    @staticmethod
    async def _notify_revocation(family_id: str) -> None:
        # IM 是可选模块，且其受管执行依赖本服务，不能在构造时反向注入。
        provider = ApplicationContext.current().container.get_optional(SocketRevocationProvider)
        if provider is not None:
            await provider.invalidate(family_id)

    def _expected_session_identity(
        self, user_id: int, user_type: int
    ) -> tuple[str, SecurityRealm, str]:
        if user_type == UserTypeEnum.MEMBER.code:
            return self.MEMBER_DOMAIN, SecurityRealm.ACCOUNT, str(user_id)
        if user_type == UserTypeEnum.ADMIN.code:
            return self.settings.default_domain, SecurityRealm.ACCOUNT, str(user_id)
        if user_type == UserTypeEnum.CLIENT.code:
            return self.settings.default_domain, SecurityRealm.CLIENT, f"client:{user_id}"
        raise SecurityException(SecurityErrorCodes.INVALID)

    @override
    async def revoke_session(self, session: LoginSession):
        if (
            session.application_id != self.settings.application_id
            or session.domain not in self.settings.domains
        ):
            raise SecurityException(SecurityErrorCodes.INVALID)
        if session.domain == self.MEMBER_DOMAIN:
            capability = "member.auth.revoke"
        elif session.domain == self.settings.default_domain:
            capability = "system.auth.revoke"
        else:
            raise SecurityException(SecurityErrorCodes.INVALID)
        if (
            not isinstance(session.token_digest, str)
            or not session.token_digest
            or not isinstance(session.family_id, str)
            or not session.family_id
        ):
            raise SecurityException(SecurityErrorCodes.INVALID)
        record = await self.authentication.token_revocation_facts(
            session.token_digest,
            session.application_id,
            session.domain,
        )
        if record is None:
            return
        expected_domain, expected_realm, expected_account_id = self._expected_session_identity(
            record["user_id"], record["user_type"]
        )
        if (
            record["family_id"] != session.family_id
            or record["application_id"] != session.application_id
            or record["domain"] != session.domain
            or expected_domain != session.domain
            or session.realm is not expected_realm
            or session.account_id != expected_account_id
        ):
            raise SecurityException(SecurityErrorCodes.INVALID)
        async with self.workloads.scope(capability):
            await self._revoke_family(record["family_id"])

    def _matches_domain_token(self, token, *, target_domain: str) -> bool:
        return (
            token is not None
            and token.application_id == self.settings.application_id
            and token.domain == target_domain
            and self._domain_for_user_type(token.user_type) == target_domain
        )

    @staticmethod
    def _same_session_family(
        access_row: OAuth2AccessTokenDO, refresh_row: OAuth2RefreshTokenDO
    ) -> bool:
        return (
            access_row.user_id == refresh_row.user_id
            and access_row.user_type == refresh_row.user_type
            and access_row.family_id == refresh_row.family_id
        )

    def _matches_refresh_access_token(
        self,
        access_row: OAuth2AccessTokenDO | None,
        refresh_row: OAuth2RefreshTokenDO,
        *,
        target_domain: str,
    ) -> bool:
        return (
            self._matches_domain_token(access_row, target_domain=target_domain)
            and access_row.client_id == refresh_row.client_id
            and self._same_session_family(access_row, refresh_row)
        )

    @override
    @transactional
    async def remove_access_token(self, access_token: str, *, domain: str):
        target_domain = self._require_domain(domain)
        token = await self.access_tokens.select_by_digest(OpaqueToken.digest(access_token))
        if not self._matches_domain_token(token, target_domain=target_domain):
            return None
        await self._revoke_family(token.family_id)
        return token

    @override
    @transactional
    async def remove_refresh_token(self, refresh_token: str, *, domain: str):
        target_domain = self._require_domain(domain)
        token = await self.refresh_tokens.select_by_digest(OpaqueToken.digest(refresh_token))
        if not self._matches_domain_token(token, target_domain=target_domain):
            return None
        await self._revoke_family(token.family_id)
        return token

    @override
    @transactional
    async def revoke_logout_credentials(
        self, access_token: str | None, refresh_token: str | None, *, domain: str
    ):
        """在撤销前分别核对双凭据所属应用、域、主体与会话族，冲突时零写拒绝，同族仅撤销一次。"""
        target_domain = self._require_domain(domain)
        access_row = None
        if access_token is not None:
            candidate = await self.access_tokens.select_by_digest(OpaqueToken.digest(access_token))
            if self._matches_domain_token(candidate, target_domain=target_domain):
                access_row = candidate
        refresh_row = None
        if refresh_token is not None:
            candidate = await self.refresh_tokens.select_by_digest(
                OpaqueToken.digest(refresh_token)
            )
            if self._matches_domain_token(candidate, target_domain=target_domain):
                refresh_row = candidate
        if (
            access_row is not None
            and refresh_row is not None
            and not self._same_session_family(access_row, refresh_row)
        ):
            raise SecurityException(SecurityErrorCodes.INVALID)
        target = access_row if access_row is not None else refresh_row
        if target is None:
            return None
        await self._revoke_family(target.family_id)
        return target

    @override
    async def revoke_user_tokens(self, user_id: int, user_type: int) -> None:
        """吊销指定账号的全部活跃访问令牌与刷新令牌会话族。"""
        async with self.database.transaction() as session:
            access_rows = await self.access_tokens.select_list(
                OAuth2AccessTokenDO.user_id == user_id,
                OAuth2AccessTokenDO.user_type == user_type,
                OAuth2AccessTokenDO.revoked.is_(False),
            )
            refresh_rows = await self.refresh_tokens.select_list(
                OAuth2RefreshTokenDO.user_id == user_id,
                OAuth2RefreshTokenDO.user_type == user_type,
                OAuth2RefreshTokenDO.revoked.is_(False),
            )
            targets = access_rows + refresh_rows
            if not targets:
                return

            # 与设备踢出、批量退出保持相同锁序，避免先锁已消费的刷新行再等待新行。
            await session.execute(
                select(OAuth2ClientDO.id)
                .where(OAuth2ClientDO.client_id.in_({row.client_id for row in targets}))
                .order_by(OAuth2ClientDO.id)
                .with_for_update()
            )
            for family_id in sorted({row.family_id for row in targets}):
                await self._revoke_family(family_id)

    @override
    async def revoke_other_families(
        self, user_id: int, user_type: int, current_family_id: str
    ) -> None:
        """保留本次登录，撤销其余仍能访问或续期的会话族。"""
        access, refresh = OAuth2AccessTokenDO, OAuth2RefreshTokenDO
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        async with self.database.transaction() as session:
            active = select(access.family_id, access.client_id).where(
                access.user_id == user_id,
                access.user_type == user_type,
                access.family_id != current_family_id,
                access.revoked.is_(False),
                access.expires_time > now,
            )
            # 续期可能在到期前已通过校验，即使刷新行刚到期也要等待续期提交。
            renewable = select(refresh.family_id, refresh.client_id).where(
                refresh.user_id == user_id,
                refresh.user_type == user_type,
                refresh.family_id != current_family_id,
                refresh.revoked.is_(False),
                refresh.consumed_time.is_(None),
            )
            targets = (await session.execute(active.union_all(renewable))).all()
            if not targets:
                return

            # 与续期保持客户端在前、令牌在后的锁序，等在途轮换提交后再撤销整族。
            await session.execute(
                select(OAuth2ClientDO.id)
                .where(OAuth2ClientDO.client_id.in_({row.client_id for row in targets}))
                .order_by(OAuth2ClientDO.id)
                .with_for_update()
            )
            for family_id in sorted({row.family_id for row in targets}):
                await self._revoke_family(family_id)

    @override
    async def revoke_active_families(
        self, user_id: int, user_type: int, family_ids: Collection[str]
    ) -> int:
        """按归属撤销目标会话族，返回其中仍有有效访问或刷新凭据的族数。"""
        candidates = sorted(set(family_ids))
        if not candidates:
            return 0
        access, refresh = OAuth2AccessTokenDO, OAuth2RefreshTokenDO
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        active = select(access.client_id, access.family_id, access.expires_time).where(
            access.user_id == user_id,
            access.user_type == user_type,
            access.revoked.is_(False),
            access.expires_time > now,
        )
        # 续期可能已在到期前通过校验，未消费的刷新行即使刚到期也要等待并撤销。
        renewable = select(refresh.client_id, refresh.family_id, refresh.expires_time).where(
            refresh.user_id == user_id,
            refresh.user_type == user_type,
            refresh.revoked.is_(False),
            refresh.consumed_time.is_(None),
        )
        # 沿用令牌 Mapper 每批 500 个族的限制，汇总所有客户端后统一按主键加锁。
        queries = [
            (
                renewable.where(refresh.family_id.in_(batch)),
                active.where(access.family_id.in_(batch)),
            )
            for batch in batched(candidates, 500)
        ]
        async with self.database.transaction() as session:
            client_ids: set[str] = set()
            for refresh_query, access_query in queries:
                targets = await session.execute(refresh_query.union_all(access_query))
                client_ids.update(targets.scalars())
            if not client_ids:
                return 0

            # 和续期保持一致，先锁客户端，再锁刷新行和访问行。
            await session.execute(
                select(OAuth2ClientDO.id)
                .where(OAuth2ClientDO.client_id.in_(client_ids))
                .order_by(OAuth2ClientDO.id)
                .with_for_update()
            )

            # MySQL 可重复读下普通查询仍会看到旧快照，必须用锁定读复核轮换后的记录。
            rows = []
            for refresh_query, access_query in queries:
                rows.extend(await session.execute(refresh_query.with_for_update()))
                rows.extend(await session.execute(access_query.with_for_update()))
            for family_id in sorted({row.family_id for row in rows}):
                await self._revoke_family(family_id)
            # 过期旧族一并清理，但不能把已离线设备计作成功踢出。
            return len({row.family_id for row in rows if row.expires_time > now})

    @override
    @transactional
    async def remove_access_token_batch(self, ids: list[int]) -> int:
        tokens = await self.access_tokens.select_by_ids(ids)
        for family_id in {token.family_id for token in tokens}:
            await self._revoke_family(family_id)
        return len(tokens)

    @override
    async def get_access_token_page(self, req_vo):
        return await self.access_tokens.select_page(req_vo)

    @override
    async def get_active_access_tokens_by_user_id(
        self, user_id: int, user_type: int
    ) -> list[OAuth2AccessTokenDO]:
        """仅查询指定用户尚未吊销且仍有效或可续期的访问令牌。"""
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        active_refresh_families = await self.refresh_tokens.select_active_family_ids_by_user_id(
            user_id, user_type, now
        )
        return await self.access_tokens.select_active_list_by_user_id(
            user_id, user_type, now, active_refresh_families
        )

    @override
    async def verify_token_and_get_user(self, token: str, user_type: int) -> LoginSession:
        target_domain = self._domain_for_user_type(user_type)
        identity = await self._validated(token, domain=target_domain)
        if identity.domain == self.MEMBER_DOMAIN:
            expected = UserTypeEnum.MEMBER.code
        elif identity.realm is SecurityRealm.CLIENT:
            expected = UserTypeEnum.CLIENT.code
        else:
            expected = UserTypeEnum.ADMIN.code
        if user_type != expected:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return identity

    @override
    async def build_user_info(self, user_id: int, user_type: int) -> dict:
        self._domain_for_user_type(user_type)
        if user_type == UserTypeEnum.CLIENT.code:
            return {}
        if user_type == UserTypeEnum.MEMBER.code:
            provider = self._member_subject_provider()
            if provider is None:
                raise SecurityException(SecurityErrorCodes.INVALID)
            member = await provider.get_subject(user_id)
            if member is None or member.id != user_id:
                raise SecurityException(SecurityErrorCodes.INVALID)
            return {
                "id": member.id,
                "nickname": member.nickname,
                "avatar": member.avatar,
                "mobile": member.mobile,
            }
        user = await self.authentication.user_by_id(user_id)
        if user is None:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return {
            "id": user.id,
            "username": user.username,
            "nickname": user.nickname,
            "avatar": user.avatar,
            "dept_id": user.dept_id,
        }

    async def create_socket_ticket(self, audience: str) -> str:
        identity = await self.websocket.authorize_ticket(audience)
        ticket = OpaqueToken.generate()
        await self.ticket_cache.set(
            SystemCacheKeyConstants.WEBSOCKET_TICKET,
            OpaqueToken.digest(ticket),
            {
                "digest": identity.token_digest,
                "audience": audience,
                "application_id": identity.application_id,
                "domain": identity.domain,
            },
        )
        return ticket

    async def consume_socket_ticket(
        self, ticket: str, *, application_id: str, domain: str, audience: str
    ) -> LoginSession:
        result = await self.ticket_cache.get_and_delete(
            SystemCacheKeyConstants.WEBSOCKET_TICKET, OpaqueToken.digest(ticket)
        )
        if (
            not result.hit
            or "audience" not in result.value
            or result.value["audience"] != audience
            or result.value["application_id"] != application_id
            or result.value["domain"] != domain
        ):
            raise SecurityException(SecurityErrorCodes.INVALID)
        session = await self.resolve_session(
            result.value["digest"], application_id=application_id, domain=domain
        )
        if session is None:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return session

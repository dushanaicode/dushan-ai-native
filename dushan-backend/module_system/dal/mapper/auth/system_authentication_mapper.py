from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import and_, bindparam, func, select

from framework.common.enums import UserTypeEnum
from framework.starter_database.public import (
    AuthenticationReader,
    SessionProvider,
)
from framework.starter_di.public import (
    repository,
)
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
from module_system.dal.dataobject.permission.authorization_revision_do import (
    AuthorizationRevisionDO,
)
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO


@repository
class SystemAuthenticationMapper:
    """认证所需的有限主库投影；普通用户 CRUD 仍使用受保护 AdminUserMapper。"""

    def __init__(self, database: SessionProvider):
        self.database = database
        self._read_session = self._prepare_session()
        self._read_revision = AuthenticationReader.prepare(
            (AdminUserDO, AuthorizationRevisionDO),
            select(
                AdminUserDO.__table__.c.authorization_revision.label("user_revision"),
                select(AuthorizationRevisionDO.__table__.c.revision)
                .where(AuthorizationRevisionDO.__table__.c.id == 1)
                .scalar_subquery()
                .label("global_revision"),
            )
            .select_from(AdminUserDO.__table__)
            .where(AdminUserDO.__table__.c.id == bindparam("subject_id")),
        )

    def _reader(self):
        return AuthenticationReader(
            self.database,
            (AdminUserDO, OAuth2AccessTokenDO, OAuth2ClientDO, AuthorizationRevisionDO),
        )

    @staticmethod
    def normalize_username(username: str) -> str:
        return username.strip().lower()

    @staticmethod
    def normalize_email(email: str) -> str:
        return email.strip().casefold()

    async def user_by_username(self, username: str):
        normalized = self.normalize_username(username)
        return await self._user(func.lower(AdminUserDO.__table__.c.username) == normalized)

    async def user_by_mobile(self, mobile: str):
        return await self._user(AdminUserDO.__table__.c.mobile == mobile)

    async def user_by_email(self, email: str):
        normalized = self.normalize_email(email)
        return await self._user(func.lower(AdminUserDO.__table__.c.email) == normalized)

    async def user_by_id(self, user_id: int):
        return await self._user(AdminUserDO.__table__.c.id == user_id)

    async def _exists_other(self, condition, excluded_user_ids: Collection[int]) -> bool:
        statement = select(AdminUserDO.__table__.c.id).where(condition)
        if excluded_user_ids:
            statement = statement.where(AdminUserDO.__table__.c.id.notin_(excluded_user_ids))
        rows = await self._reader().read(statement.limit(1))
        return bool(rows)

    async def username_taken(self, username: str, exclude_user_id: int | None = None) -> bool:
        normalized = self.normalize_username(username)
        excluded = () if exclude_user_id is None else (exclude_user_id,)
        return await self._exists_other(
            func.lower(AdminUserDO.__table__.c.username) == normalized, excluded
        )

    async def mobile_taken(self, mobile: str, exclude_user_id: int | None = None) -> bool:
        excluded = () if exclude_user_id is None else (exclude_user_id,)
        return await self._exists_other(AdminUserDO.__table__.c.mobile == mobile, excluded)

    async def mobile_taken_excluding(self, mobile: str, excluded_user_ids: Collection[int]) -> bool:
        return await self._exists_other(AdminUserDO.__table__.c.mobile == mobile, excluded_user_ids)

    async def email_taken(self, email: str, exclude_user_id: int | None = None) -> bool:
        normalized = self.normalize_email(email)
        excluded = () if exclude_user_id is None else (exclude_user_id,)
        return await self._exists_other(
            func.lower(AdminUserDO.__table__.c.email) == normalized, excluded
        )

    async def email_taken_excluding(self, email: str, excluded_user_ids: Collection[int]) -> bool:
        normalized = self.normalize_email(email)
        return await self._exists_other(
            func.lower(AdminUserDO.__table__.c.email) == normalized, excluded_user_ids
        )

    async def _user(self, condition):
        rows = await self._reader().read(select(AdminUserDO.__table__).where(condition))
        if len(rows) > 1:
            raise ValueError("认证标识不唯一")
        return None if not rows else AdminUserDO(**rows[0])

    @staticmethod
    def _prepare_session():
        access, user, client, revision = (
            OAuth2AccessTokenDO.__table__,
            AdminUserDO.__table__,
            OAuth2ClientDO.__table__,
            AuthorizationRevisionDO.__table__,
        )
        statement = (
            select(
                *access.c,
                user.c.status.label("account_status"),
                user.c.credential_revision.label("current_user_credential_revision"),
                user.c.authorization_revision.label("user_authorization_revision"),
                user.c.dept_id.label("account_dept_id"),
                client.c.id.label("client_record_id"),
                client.c.status.label("client_status"),
                client.c.user_type.label("client_user_type"),
                client.c.credential_revision.label("current_client_credential_revision"),
                select(revision.c.revision)
                .where(revision.c.id == 1)
                .scalar_subquery()
                .label("global_revision"),
            )
            .select_from(access)
            .outerjoin(
                user,
                and_(
                    access.c.user_type == UserTypeEnum.ADMIN.code,
                    access.c.user_id == user.c.id,
                ),
            )
            .join(client, access.c.client_id == client.c.client_id)
            .where(
                access.c.token_digest == bindparam("digest"),
                access.c.application_id == bindparam("app"),
                access.c.domain == bindparam("domain"),
            )
        )
        return AuthenticationReader.prepare(
            (AdminUserDO, OAuth2AccessTokenDO, OAuth2ClientDO, AuthorizationRevisionDO), statement
        )

    async def session_facts(self, digest: str, application_id: str, domain: str):
        rows = await self._read_session(
            self.database, digest=digest, app=application_id, domain=domain
        )
        if len(rows) > 1:
            raise ValueError("令牌定位键不唯一")
        return None if not rows else rows[0]

    async def token_revocation_facts(self, digest: str, application_id: str, domain: str):
        access = OAuth2AccessTokenDO.__table__
        statement = (
            select(
                access.c.token_digest,
                access.c.family_id,
                access.c.user_id,
                access.c.user_type,
                access.c.application_id,
                access.c.domain,
            )
            .where(
                access.c.token_digest == digest,
                access.c.application_id == application_id,
                access.c.domain == domain,
            )
            .limit(2)
        )
        rows = await self._reader().read(statement)
        if len(rows) > 1:
            raise ValueError("令牌定位键不唯一")
        return None if not rows else rows[0]

    async def authorization_revision(self, user_id: int):
        rows = await self._read_revision(self.database, subject_id=user_id)
        if not rows:
            raise ValueError("授权主体或权限版本不存在")
        if len(rows) > 1:
            raise ValueError("授权主体不唯一")
        row = rows[0]
        global_revision = row["global_revision"]
        if global_revision is None:
            raise ValueError("认证授权缺少全局授权版本")
        user_revision = row["user_revision"]
        if user_revision is None:
            raise ValueError("认证授权缺少主体授权版本")
        return f"{global_revision}:{user_revision}"

    async def department_members(self, department_ids: set[int]):
        rows = await self._reader().read(
            select(AdminUserDO.__table__.c.id).where(
                AdminUserDO.__table__.c.dept_id.in_(department_ids)
            )
        )
        return frozenset((str(row["id"]) for row in rows))

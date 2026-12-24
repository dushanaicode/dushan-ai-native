from __future__ import annotations

from sqlalchemy import select, update

from framework.starter_database.public import (
    SessionProvider,
)
from framework.starter_di.public import (
    ApplicationContext,
    Inject,
    service,
)
from module_system.dal.dataobject.permission.authorization_revision_do import (
    AuthorizationRevisionDO,
)
from module_system.service.permission.authorization_revision_service import (
    AuthorizationRevisionService,
)
from module_system.spi.permission.authorization_change_provider import AuthorizationChangeProvider


@service(interface=AuthorizationRevisionService)
class AuthorizationRevisionServiceImpl(AuthorizationRevisionService):
    database: SessionProvider = Inject()

    async def current(self) -> int:
        async with self.database.read_session(force_primary=True) as session:
            revision = (
                await session.execute(
                    select(AuthorizationRevisionDO.revision).where(AuthorizationRevisionDO.id == 1)
                )
            ).scalar_one_or_none()
            if revision is None:
                raise ValueError("缺少系统授权版本初始行")
            return int(revision)

    async def lock_current(self) -> int:
        async with self.database.transaction() as session:
            revision = (
                await session.execute(
                    select(AuthorizationRevisionDO.revision)
                    .where(AuthorizationRevisionDO.id == 1)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if revision is None:
                raise ValueError("缺少系统授权版本初始行")
            return int(revision)

    async def advance(self):
        async with self.database.transaction() as session:
            result = await session.execute(
                update(AuthorizationRevisionDO)
                .where(AuthorizationRevisionDO.id == 1)
                .values(revision=AuthorizationRevisionDO.revision + 1)
            )
            if result.rowcount != 1:
                raise ValueError("缺少系统授权版本初始行")
            provider = ApplicationContext.current().container.get_optional(
                AuthorizationChangeProvider
            )
            if provider is not None:
                self.database.after_commit(
                    provider.authorization_changed, required=True, name="authorization-change"
                )

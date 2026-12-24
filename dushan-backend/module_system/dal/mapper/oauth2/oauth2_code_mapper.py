from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import select

from framework.starter_database.public import (
    BaseMapper,
)
from framework.starter_di.public import (
    mapper,
)
from module_system.dal.dataobject.oauth2.oauth2_code_do import OAuth2CodeDO


@mapper()
class OAuth2CodeMapper(BaseMapper[OAuth2CodeDO]):
    def __init__(self):
        super().__init__(OAuth2CodeDO)

    async def select_by_digest(self, code_digest: str) -> OAuth2CodeDO:
        stmt = select(OAuth2CodeDO).where(OAuth2CodeDO.code_digest == code_digest)
        result = await self.read(stmt)
        return result.scalar_one_or_none()

    async def select_unconsumed_by_client_ids(
        self, client_ids: Collection[str]
    ) -> list[OAuth2CodeDO]:
        unique_ids = sorted(set(client_ids))
        if not unique_ids:
            return []
        stmt = select(OAuth2CodeDO).where(
            OAuth2CodeDO.client_id.in_(unique_ids),
            OAuth2CodeDO.consumed.is_(False),
        )
        result = await self.read_from_primary(stmt)
        return list(result.scalars().all())

    async def consume_unconsumed_by_client_ids(self, client_ids: Collection[str]) -> int:
        unique_ids = sorted(set(client_ids))
        if not unique_ids:
            return 0
        return await self.update_by_condition(
            {"consumed": True},
            OAuth2CodeDO.client_id.in_(unique_ids),
            OAuth2CodeDO.consumed.is_(False),
        )

    async def consume_by_ids(self, ids: Collection[int]) -> int:
        unique_ids = sorted(set(ids))
        if not unique_ids:
            return 0
        return await self.update_by_condition(
            {"consumed": True},
            OAuth2CodeDO.id.in_(unique_ids),
            OAuth2CodeDO.consumed.is_(False),
        )

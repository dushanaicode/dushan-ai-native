from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from sqlalchemy import select

from framework.starter_database.public import (
    BaseMapper,
)
from framework.starter_di.public import (
    mapper,
)
from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO


@mapper
class OAuth2RefreshTokenMapper(BaseMapper[OAuth2RefreshTokenDO]):
    _FAMILY_BATCH_SIZE = 500

    def __init__(self):
        super().__init__(OAuth2RefreshTokenDO)

    async def select_by_digest(self, token_digest: str) -> OAuth2RefreshTokenDO | None:
        result = await self.read_from_primary(
            select(OAuth2RefreshTokenDO).where(OAuth2RefreshTokenDO.token_digest == token_digest)
        )
        return result.scalar_one_or_none()

    async def select_active_family_ids_by_user_id(
        self, user_id: int, user_type: int, now: datetime
    ) -> set[str]:
        """查询指定用户未吊销、未消费且未过期的刷新令牌会话族编号。"""
        stmt = (
            select(OAuth2RefreshTokenDO.family_id)
            .where(
                OAuth2RefreshTokenDO.user_id == user_id,
                OAuth2RefreshTokenDO.user_type == user_type,
                OAuth2RefreshTokenDO.revoked.is_(False),
                OAuth2RefreshTokenDO.consumed_time.is_(None),
                OAuth2RefreshTokenDO.expires_time > now,
            )
            .distinct()
        )
        result = await self.read(stmt)
        return set(result.scalars().all())

    async def select_active_family_ids_in(
        self, user_id: int, user_type: int, family_ids: Collection[str], now: datetime
    ) -> set[str]:
        """从候选会话族中筛选指定用户当前仍可续期的会话族（主库读取）。"""
        unique_ids = sorted(set(family_ids))
        if not unique_ids:
            return set()
        active: set[str] = set()
        for start in range(0, len(unique_ids), self._FAMILY_BATCH_SIZE):
            chunk = unique_ids[start : start + self._FAMILY_BATCH_SIZE]
            stmt = (
                select(OAuth2RefreshTokenDO.family_id)
                .where(
                    OAuth2RefreshTokenDO.user_id == user_id,
                    OAuth2RefreshTokenDO.user_type == user_type,
                    OAuth2RefreshTokenDO.family_id.in_(chunk),
                    OAuth2RefreshTokenDO.revoked.is_(False),
                    OAuth2RefreshTokenDO.consumed_time.is_(None),
                    OAuth2RefreshTokenDO.expires_time > now,
                )
                .distinct()
            )
            result = await self.read_from_primary(stmt)
            active.update(result.scalars().all())
        return active

    async def select_active_by_client_ids(
        self, client_ids: Collection[str]
    ) -> list[OAuth2RefreshTokenDO]:
        unique_ids = sorted(set(client_ids))
        if not unique_ids:
            return []
        stmt = select(OAuth2RefreshTokenDO).where(
            OAuth2RefreshTokenDO.client_id.in_(unique_ids),
            OAuth2RefreshTokenDO.revoked.is_(False),
        )
        result = await self.read_from_primary(stmt)
        return list(result.scalars().all())

    async def revoke_family(self, family_id: str) -> int:
        return await self.update_by_condition(
            {"revoked": True}, OAuth2RefreshTokenDO.family_id == family_id
        )

    async def revoke_by_family_ids(self, family_ids: Collection[str]) -> int:
        unique_ids = sorted(set(family_ids))
        if not unique_ids:
            return 0
        total = 0
        for start in range(0, len(unique_ids), self._FAMILY_BATCH_SIZE):
            chunk = unique_ids[start : start + self._FAMILY_BATCH_SIZE]
            total += await self.update_by_condition(
                {"revoked": True},
                OAuth2RefreshTokenDO.family_id.in_(chunk),
                OAuth2RefreshTokenDO.revoked.is_(False),
            )
        return total

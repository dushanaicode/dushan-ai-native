from __future__ import annotations

from collections.abc import Collection
from datetime import datetime, timezone

from sqlalchemy import or_, select

from framework.common.page import PageResult
from framework.starter_database.public import (
    BaseMapper,
)
from framework.starter_di.public import (
    mapper,
)
from module_system.controller.admin.oauth2.vo.token.oauth2_access_token_page_req_vo import (
    OAuth2AccessTokenPageReqVO,
)
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO


@mapper()
class OAuth2AccessTokenMapper(BaseMapper[OAuth2AccessTokenDO]):
    _FAMILY_BATCH_SIZE = 500

    def __init__(self):
        super().__init__(OAuth2AccessTokenDO)

    async def select_by_digest(self, token_digest: str) -> OAuth2AccessTokenDO | None:
        stmt = select(OAuth2AccessTokenDO).where(OAuth2AccessTokenDO.token_digest == token_digest)
        result = await self.read_from_primary(stmt)
        return result.scalar_one_or_none()

    async def select_list_by_refresh_token_id(
        self, refresh_token_id: int
    ) -> list[OAuth2AccessTokenDO]:
        stmt = select(OAuth2AccessTokenDO).where(
            OAuth2AccessTokenDO.refresh_token_id == refresh_token_id
        )
        result = await self.read(stmt)
        return list(result.scalars().all())

    async def select_active_list_by_user_id(
        self,
        user_id: int,
        user_type: int,
        now: datetime,
        active_family_ids: Collection[str],
    ) -> list[OAuth2AccessTokenDO]:
        """仅查询指定用户未吊销且访问令牌未过期或属于可续期会话族的记录。"""
        unique_families = sorted(set(active_family_ids))
        if len(unique_families) <= self._FAMILY_BATCH_SIZE:
            condition = (
                or_(
                    OAuth2AccessTokenDO.expires_time > now,
                    OAuth2AccessTokenDO.family_id.in_(unique_families),
                )
                if unique_families
                else OAuth2AccessTokenDO.expires_time > now
            )
            stmt = (
                select(OAuth2AccessTokenDO)
                .where(
                    OAuth2AccessTokenDO.user_id == user_id,
                    OAuth2AccessTokenDO.user_type == user_type,
                    OAuth2AccessTokenDO.revoked.is_(False),
                    condition,
                )
                .order_by(OAuth2AccessTokenDO.create_time.desc(), OAuth2AccessTokenDO.id.desc())
            )
            result = await self.read(stmt)
            return list(result.scalars().all())

        by_id: dict[int, OAuth2AccessTokenDO] = {}
        active_stmt = select(OAuth2AccessTokenDO).where(
            OAuth2AccessTokenDO.user_id == user_id,
            OAuth2AccessTokenDO.user_type == user_type,
            OAuth2AccessTokenDO.revoked.is_(False),
            OAuth2AccessTokenDO.expires_time > now,
        )
        for row in (await self.read(active_stmt)).scalars().all():
            by_id[row.id] = row
        for start in range(0, len(unique_families), self._FAMILY_BATCH_SIZE):
            chunk = unique_families[start : start + self._FAMILY_BATCH_SIZE]
            chunk_stmt = select(OAuth2AccessTokenDO).where(
                OAuth2AccessTokenDO.user_id == user_id,
                OAuth2AccessTokenDO.user_type == user_type,
                OAuth2AccessTokenDO.revoked.is_(False),
                OAuth2AccessTokenDO.family_id.in_(chunk),
            )
            for row in (await self.read(chunk_stmt)).scalars().all():
                by_id[row.id] = row
        return sorted(by_id.values(), key=lambda item: (item.create_time, item.id), reverse=True)

    async def select_active_family_ids_in(
        self, user_id: int, user_type: int, family_ids: Collection[str], now: datetime
    ) -> set[str]:
        """从候选会话族中筛选指定用户当前访问令牌未吊销且未过期的会话族（主库读取）。"""
        unique_ids = sorted(set(family_ids))
        if not unique_ids:
            return set()
        active: set[str] = set()
        for start in range(0, len(unique_ids), self._FAMILY_BATCH_SIZE):
            chunk = unique_ids[start : start + self._FAMILY_BATCH_SIZE]
            stmt = (
                select(OAuth2AccessTokenDO.family_id)
                .where(
                    OAuth2AccessTokenDO.user_id == user_id,
                    OAuth2AccessTokenDO.user_type == user_type,
                    OAuth2AccessTokenDO.family_id.in_(chunk),
                    OAuth2AccessTokenDO.revoked.is_(False),
                    OAuth2AccessTokenDO.expires_time > now,
                )
                .distinct()
            )
            result = await self.read_from_primary(stmt)
            active.update(result.scalars().all())
        return active

    async def select_active_by_client_ids(
        self, client_ids: Collection[str]
    ) -> list[OAuth2AccessTokenDO]:
        unique_ids = sorted(set(client_ids))
        if not unique_ids:
            return []
        stmt = select(OAuth2AccessTokenDO).where(
            OAuth2AccessTokenDO.client_id.in_(unique_ids),
            OAuth2AccessTokenDO.revoked.is_(False),
        )
        result = await self.read_from_primary(stmt)
        return list(result.scalars().all())

    async def select_digests_by_family_ids(self, family_ids: Collection[str]) -> list[str]:
        unique_ids = sorted(set(family_ids))
        if not unique_ids:
            return []
        digests: list[str] = []
        for start in range(0, len(unique_ids), self._FAMILY_BATCH_SIZE):
            chunk = unique_ids[start : start + self._FAMILY_BATCH_SIZE]
            stmt = select(OAuth2AccessTokenDO.token_digest).where(
                OAuth2AccessTokenDO.family_id.in_(chunk)
            )
            result = await self.read_from_primary(stmt)
            digests.extend(result.scalars().all())
        return digests

    async def revoke_by_family_ids(self, family_ids: Collection[str]) -> int:
        unique_ids = sorted(set(family_ids))
        if not unique_ids:
            return 0
        total = 0
        for start in range(0, len(unique_ids), self._FAMILY_BATCH_SIZE):
            chunk = unique_ids[start : start + self._FAMILY_BATCH_SIZE]
            total += await self.update_by_condition(
                {"revoked": True},
                OAuth2AccessTokenDO.family_id.in_(chunk),
                OAuth2AccessTokenDO.revoked.is_(False),
            )
        return total

    async def select_page(
        self, req_vo: OAuth2AccessTokenPageReqVO
    ) -> PageResult[OAuth2AccessTokenDO]:
        stmt = select(OAuth2AccessTokenDO)
        if req_vo.user_id is not None:
            stmt = stmt.where(OAuth2AccessTokenDO.user_id == req_vo.user_id)
        if req_vo.user_type is not None:
            stmt = stmt.where(OAuth2AccessTokenDO.user_type == req_vo.user_type)
        if req_vo.client_id:
            stmt = stmt.where(OAuth2AccessTokenDO.client_id == req_vo.client_id)
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(OAuth2AccessTokenDO.create_time.between(start_time, end_time))
        stmt = stmt.where(
            OAuth2AccessTokenDO.expires_time > datetime.now(timezone.utc).replace(tzinfo=None)
        )
        stmt = stmt.order_by(OAuth2AccessTokenDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

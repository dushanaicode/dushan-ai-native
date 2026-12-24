from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import Result, select, update

from framework.starter_database.public import (
    BaseMapper,
)
from framework.starter_di.public import (
    mapper,
)
from module_system.dal.dataobject.oauth2.oauth2_approve_do import OAuth2ApproveDO


@mapper()
class OAuth2ApproveMapper(BaseMapper[OAuth2ApproveDO]):
    def __init__(self):
        super().__init__(OAuth2ApproveDO)

    async def update(self, update_obj: OAuth2ApproveDO) -> int:
        stmt = (
            update(OAuth2ApproveDO)
            .where(
                OAuth2ApproveDO.user_id == update_obj.user_id,
                OAuth2ApproveDO.user_type == update_obj.user_type,
                OAuth2ApproveDO.client_record_id == update_obj.client_record_id,
                OAuth2ApproveDO.client_id == update_obj.client_id,
                OAuth2ApproveDO.scope == update_obj.scope,
                OAuth2ApproveDO.deleted.is_(False),
            )
            .values(approved=update_obj.approved, expires_time=update_obj.expires_time)
        )
        result: Result = await self.write(stmt)
        return result.rowcount

    async def select_list_by_user_id_and_user_type_and_client_record_id(
        self, user_id: int, user_type: int, client_record_id: int, client_id: str
    ) -> list[OAuth2ApproveDO]:
        stmt = select(OAuth2ApproveDO).where(
            OAuth2ApproveDO.user_id == user_id,
            OAuth2ApproveDO.user_type == user_type,
            OAuth2ApproveDO.client_record_id == client_record_id,
            OAuth2ApproveDO.client_id == client_id,
        )
        result = await self.read_from_primary(stmt)
        return list(result.scalars().all())

    async def delete_by_client_record_id(self, client_record_id: int) -> int:
        return await self.soft_delete_by_condition(
            OAuth2ApproveDO.client_record_id == client_record_id
        )

    async def delete_by_client_record_ids(self, client_record_ids: Collection[int]) -> int:
        unique_ids = sorted(set(client_record_ids))
        if not unique_ids:
            return 0
        return await self.soft_delete_by_condition(OAuth2ApproveDO.client_record_id.in_(unique_ids))

    async def delete_by_client_record_id_and_scopes(
        self, client_record_id: int, scopes: Collection[str]
    ) -> int:
        unique_scopes = sorted(set(scopes))
        if not unique_scopes:
            return 0
        return await self.soft_delete_by_condition(
            OAuth2ApproveDO.client_record_id == client_record_id,
            OAuth2ApproveDO.scope.in_(unique_scopes),
        )

    async def delete_by_client_record_id_and_user_types(
        self, client_record_id: int, user_types: Collection[int]
    ) -> int:
        unique_types = sorted(set(user_types))
        if not unique_types:
            return 0
        return await self.soft_delete_by_condition(
            OAuth2ApproveDO.client_record_id == client_record_id,
            OAuth2ApproveDO.user_type.in_(unique_types),
        )

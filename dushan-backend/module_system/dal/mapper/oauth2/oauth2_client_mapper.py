from __future__ import annotations

from sqlalchemy import select

from framework.common.page import PageResult
from framework.common.utils import StrUtils
from framework.starter_database.public import (
    BaseMapper,
)
from framework.starter_di.public import (
    mapper,
)
from module_system.api.oauth2.dto.oauth2_client_dto import OAuth2ClientDTO
from module_system.controller.admin.oauth2.vo.client.oauth2_client_page_req_vo import (
    OAuth2ClientPageReqVO,
)
from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO


@mapper()
class OAuth2ClientMapper(BaseMapper[OAuth2ClientDO]):
    def __init__(self):
        super().__init__(OAuth2ClientDO)

    async def select_page(self, req_vo: OAuth2ClientPageReqVO) -> PageResult[OAuth2ClientDO]:
        stmt = select(OAuth2ClientDO)
        if req_vo.name:
            escaped = StrUtils.escape_like(req_vo.name)
            stmt = stmt.where(OAuth2ClientDO.name.ilike(f"%{escaped}%", escape="\\"))
        if req_vo.status is not None:
            stmt = stmt.where(OAuth2ClientDO.status == req_vo.status)
        if req_vo.user_type is not None:
            stmt = stmt.where(OAuth2ClientDO.user_type == req_vo.user_type)
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(OAuth2ClientDO.create_time.between(start_time, end_time))
        stmt = stmt.order_by(OAuth2ClientDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    async def select_by_client_id(self, client_id: str) -> OAuth2ClientDO | None:
        query = select(OAuth2ClientDO).where(OAuth2ClientDO.client_id == client_id)
        result = await self.read(query)
        return result.scalar_one_or_none()

    async def select_by_id_for_update(self, client_id: int) -> OAuth2ClientDO | None:
        stmt = select(OAuth2ClientDO).where(OAuth2ClientDO.id == client_id).with_for_update()
        result = await self.execute(stmt)
        return result.scalar_one_or_none()

    async def select_by_ids_for_update(self, ids: list[int]) -> list[OAuth2ClientDO]:
        unique_ids = sorted(set(ids))
        if not unique_ids:
            return []
        stmt = (
            select(OAuth2ClientDO)
            .where(OAuth2ClientDO.id.in_(unique_ids))
            .order_by(OAuth2ClientDO.id.asc())
            .with_for_update()
        )
        result = await self.execute(stmt)
        return list(result.scalars().all())

    async def select_by_client_id_for_validation(self, client_id: str) -> OAuth2ClientDO | None:
        stmt = select(OAuth2ClientDO).where(OAuth2ClientDO.client_id == client_id)
        async with self.session_provider.read_session(
            source=self.datasource, force_primary=True
        ) as session:
            if not session.sync_session.readonly:
                stmt = stmt.with_for_update()
            result = await session.execute(stmt)
            return result.scalar_one_or_none()

    async def select_details_dto_by_client_id(self, client_id: str) -> OAuth2ClientDTO | None:
        client = await self.select_by_client_id(client_id)
        if not client:
            return None
        return OAuth2ClientDTO(
            id=client.id,
            client_id=client.client_id,
            secret=client.secret,
            name=client.name,
            logo=client.logo,
            description=client.description,
            status=client.status,
            user_type=client.user_type,
            credential_revision=client.credential_revision,
            access_token_validity_seconds=client.access_token_validity_seconds,
            refresh_token_validity_seconds=client.refresh_token_validity_seconds,
            redirect_uris=client.redirect_uris,
            authorized_grant_types=client.authorized_grant_types,
            scopes=client.scopes,
            auto_approve_scopes=client.auto_approve_scopes,
            authorities=client.authorities,
            resource_ids=client.resource_ids,
            additional_information=client.additional_information,
        )

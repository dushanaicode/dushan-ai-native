from __future__ import annotations

from collections.abc import Collection
from typing import Protocol, runtime_checkable

from framework.starter_security.public import (
    LoginSession,
)
from module_system.api.oauth2.dto.oauth2_access_token_resp_dto import OAuth2AccessTokenRespDTO
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO


@runtime_checkable
class OAuth2TokenService(Protocol):
    async def token_exists(self, token: str, *, refresh: bool, domain: str) -> bool: ...

    async def create_access_token(
        self,
        user_id: int,
        user_type: int,
        client_id: str,
        scopes: list[str],
        *,
        grant_type: str | None = None,
    ) -> OAuth2AccessTokenRespDTO: ...

    async def refresh_access_token(
        self, refresh_token: str, client_id: str | None, *, domain: str
    ) -> OAuth2AccessTokenRespDTO: ...

    async def refresh_session_access_token(
        self,
        refresh_token: str,
        access_token: str,
        client_id: str | None,
        *,
        domain: str,
    ) -> OAuth2AccessTokenRespDTO: ...

    async def resolve_session(
        self, token_digest: str, *, application_id: str, domain: str
    ) -> LoginSession | None: ...

    async def check_access_token(
        self, access_token: str, *, domain: str
    ) -> OAuth2AccessTokenDO: ...

    async def get_access_token(
        self, access_token: str, *, domain: str
    ) -> OAuth2AccessTokenDO | None: ...

    async def find_access_token(
        self, access_token: str, *, domain: str
    ) -> OAuth2AccessTokenDO | None: ...

    async def revoke_session(self, session: LoginSession): ...

    async def remove_access_token(self, access_token: str, *, domain: str): ...

    async def remove_refresh_token(self, refresh_token: str, *, domain: str): ...

    async def revoke_logout_credentials(
        self, access_token: str | None, refresh_token: str | None, *, domain: str
    ): ...

    async def revoke_user_tokens(self, user_id: int, user_type: int) -> None: ...

    async def revoke_other_families(
        self, user_id: int, user_type: int, current_family_id: str
    ) -> None: ...

    async def revoke_active_families(
        self, user_id: int, user_type: int, family_ids: Collection[str]
    ) -> int: ...

    async def remove_access_token_batch(self, ids: list[int]) -> int: ...

    async def get_access_token_page(self, req_vo): ...

    async def get_active_access_tokens_by_user_id(
        self, user_id: int, user_type: int
    ) -> list[OAuth2AccessTokenDO]: ...

    async def verify_token_and_get_user(self, token: str, user_type: int) -> LoginSession: ...

    async def build_user_info(self, user_id: int, user_type: int) -> dict: ...

    async def create_socket_ticket(self, audience: str) -> str: ...

    async def consume_socket_ticket(
        self, ticket: str, *, application_id: str, domain: str, audience: str
    ) -> LoginSession: ...

from typing import Protocol, runtime_checkable

from framework.common.enums import UserTypeEnum
from module_system.api.oauth2.dto.oauth2_session_dto import OAuth2SessionDTO
from module_system.api.oauth2.dto.oauth2_user_session_dto import OAuth2UserSessionDTO


@runtime_checkable
class OAuth2SessionService(Protocol):
    async def list_sessions(self) -> list[OAuth2SessionDTO]: ...
    async def revoke_session(self, family_id: str) -> None: ...

    async def list_user_sessions(
        self, user_id: int, user_type: UserTypeEnum
    ) -> list[OAuth2UserSessionDTO]: ...

    async def revoke_user_session(
        self, user_id: int, user_type: UserTypeEnum, family_id: str
    ) -> None: ...

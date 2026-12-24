from __future__ import annotations

from typing import Protocol, runtime_checkable

from module_system.api.oauth2.dto.oauth2_access_token_check_resp_dto import (
    OAuth2AccessTokenCheckRespDTO,
)
from module_system.api.oauth2.dto.oauth2_access_token_create_req_dto import (
    OAuth2AccessTokenCreateReqDTO,
)
from module_system.api.oauth2.dto.oauth2_access_token_resp_dto import OAuth2AccessTokenRespDTO


@runtime_checkable
class OAuth2TokenApi(Protocol):
    """OAuth2.0 令牌 API 接口"""

    async def create_socket_ticket(self, audience: str) -> str:
        """仅为当前受管账号和已授权受众签发一次票。"""
        ...

    async def create_access_token(
        self, req_dto: OAuth2AccessTokenCreateReqDTO
    ) -> OAuth2AccessTokenRespDTO:
        """创建访问令牌"""
        ...

    async def issue_login_token(
        self, user_id: int, user_type: int, client_id: str
    ) -> OAuth2AccessTokenRespDTO:
        """校验客户端并按其默认授权范围签发登录访问令牌"""
        ...

    async def check_access_token(
        self, access_token: str, *, domain: str
    ) -> OAuth2AccessTokenCheckRespDTO:
        """检查访问令牌"""
        ...

    async def token_exists(self, token: str, *, refresh: bool, domain: str) -> bool:
        """按应用与显式认证域校验令牌记录是否存在"""
        ...

    async def remove_access_token(
        self, access_token: str, *, domain: str
    ) -> OAuth2AccessTokenCheckRespDTO | None:
        """移除访问令牌"""
        ...

    async def remove_refresh_token(
        self, refresh_token: str, *, domain: str
    ) -> OAuth2AccessTokenCheckRespDTO | None:
        """移除刷新令牌并撤销所属会话族"""
        ...

    async def refresh_access_token(
        self, refresh_token: str, client_id: str | None, *, domain: str
    ) -> OAuth2AccessTokenRespDTO:
        """刷新访问令牌"""
        ...

    async def revoke_user_tokens(self, user_id: int, user_type: int) -> None:
        """撤销指定用户的全部活跃令牌"""
        ...

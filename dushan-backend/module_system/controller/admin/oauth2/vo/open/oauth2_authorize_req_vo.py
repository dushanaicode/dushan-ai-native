from typing import Self

from pydantic import ConfigDict, model_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO


class OAuth2AuthorizeReqVO(BaseRequestVO):
    """OAuth2 授权参数按协议保留 snake_case 字段名。"""

    model_config = ConfigDict(alias_generator=None)
    redirect_uri: str
    auto_approve: bool
    response_type: str
    client_id: str
    scope: str | None = None
    state: str | None = None
    code_challenge: str | None = None
    code_challenge_method: str | None = None

    @model_validator(mode="after")
    def _validate_non_blank_identifiers(self) -> Self:
        if not self.client_id.strip():
            raise PydanticCustomError(
                "validation.system.oauth_client_required", "invalid_request: client_id 不能为空"
            )
        if not self.redirect_uri.strip():
            raise PydanticCustomError(
                "validation.system.oauth_redirect_required",
                "invalid_request: redirect_uri 不能为空",
            )
        if self.response_type == "token" and (
            self.code_challenge is not None or self.code_challenge_method is not None
        ):
            raise PydanticCustomError(
                "validation.system.implicit_pkce", "invalid_request: implicit 模式不支持 PKCE 参数"
            )
        return self

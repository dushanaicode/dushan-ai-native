from typing import Self

from pydantic import ConfigDict, model_validator

from framework.common.schemas import BaseRequestVO
from module_system.definitions.enums.oauth2.oauth2_grant_type_enum import OAuth2GrantTypeEnum


class OAuth2TokenReqVO(BaseRequestVO):
    """OAuth2 Token 请求参数（application/x-www-form-urlencoded）"""

    grant_type: str
    code: str | None = None
    redirect_uri: str | None = None
    state: str | None = None
    username: str | None = None
    password: str | None = None
    scope: str | None = None
    refresh_token: str | None = None
    code_verifier: str | None = None
    model_config = ConfigDict(alias_generator=None)

    @model_validator(mode="after")
    def _validate_required_fields_by_grant_type(self) -> Self:
        grant_type = OAuth2GrantTypeEnum.get_by_grant_type(self.grant_type)
        if grant_type is None:
            raise ValueError(f"invalid_request: 未知授权类型({self.grant_type})")
        if grant_type is OAuth2GrantTypeEnum.IMPLICIT:
            raise ValueError("invalid_request: Token 接口不支持 implicit 授权模式")
        allowed_fields: dict[OAuth2GrantTypeEnum, set[str]] = {
            OAuth2GrantTypeEnum.AUTHORIZATION_CODE: {
                "code",
                "redirect_uri",
                "state",
                "code_verifier",
            },
            OAuth2GrantTypeEnum.PASSWORD: {"username", "password", "scope"},
            OAuth2GrantTypeEnum.CLIENT_CREDENTIALS: {"scope"},
            OAuth2GrantTypeEnum.REFRESH_TOKEN: {"refresh_token"},
        }
        provided_optional_fields = {
            "code": self.code,
            "redirect_uri": self.redirect_uri,
            "state": self.state,
            "username": self.username,
            "password": self.password,
            "scope": self.scope,
            "refresh_token": self.refresh_token,
            "code_verifier": self.code_verifier,
        }
        permitted = allowed_fields[grant_type]
        for field_name, field_value in provided_optional_fields.items():
            if field_name not in permitted and field_value is not None:
                raise ValueError(f"invalid_request: {grant_type.code} 模式不允许参数 {field_name}")
        if grant_type is OAuth2GrantTypeEnum.AUTHORIZATION_CODE:
            if self.code is None or not self.code.strip():
                raise ValueError("invalid_request: authorization_code 模式缺少 code")
            if self.redirect_uri is None or not self.redirect_uri.strip():
                raise ValueError("invalid_request: authorization_code 模式缺少 redirect_uri")
        elif grant_type is OAuth2GrantTypeEnum.PASSWORD:
            if self.username is None or not self.username.strip():
                raise ValueError("invalid_request: password 模式缺少 username")
            if self.password is None or not self.password:
                raise ValueError("invalid_request: password 模式缺少 password")
        elif grant_type is OAuth2GrantTypeEnum.REFRESH_TOKEN:
            if self.refresh_token is None or not self.refresh_token.strip():
                raise ValueError("invalid_request: refresh_token 模式缺少 refresh_token")
        return self

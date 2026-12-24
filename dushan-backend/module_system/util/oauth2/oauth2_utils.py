from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from framework.common.enums import UserTypeEnum
from framework.starter_security.public import (
    OpaqueToken,
)


class OAuth2Utils:
    @staticmethod
    def append_query_param(url: str, params: dict) -> str:
        parts = urlsplit(url)
        query = [
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key not in params
        ]
        return urlunsplit(parts._replace(query=urlencode(query + list(params.items()))))

    @staticmethod
    def build_authorization_code_redirect_uri(redirect_uri, authorization_code, state=None):
        params = {"code": authorization_code}
        if state is not None:
            params["state"] = state
        return OAuth2Utils.append_query_param(redirect_uri, params)

    @staticmethod
    def build_implicit_redirect_uri(
        redirect_uri, access_token, state, expire_time, scopes, additional_information=None
    ):
        params = {
            "access_token": access_token,
            "token_type": "Bearer",
            "expires_in": OAuth2Utils.get_expires_in(expire_time),
            "scope": " ".join(scopes),
        }
        if state is not None:
            params["state"] = state
        if additional_information is not None:
            params["additional_information"] = additional_information
        return urlunsplit(urlsplit(redirect_uri)._replace(fragment=urlencode(params)))

    @staticmethod
    def build_unsuccessful_redirect(redirect_uri, response_type, state, error, description):
        params = {"error": error, "error_description": description}
        if state is not None:
            params["state"] = state
        if response_type == "token":
            return urlunsplit(urlsplit(redirect_uri)._replace(fragment=urlencode(params)))
        return OAuth2Utils.append_query_param(redirect_uri, params)

    @staticmethod
    def build_scopes(scope: str | None) -> list[str]:
        return [] if scope is None else scope.split()

    @staticmethod
    def build_scope_str(scopes: list[str]) -> str:
        return " ".join(scopes)

    @staticmethod
    def get_expires_in(expire_time: datetime) -> int:
        return max(
            0, int((expire_time - datetime.now(timezone.utc).replace(tzinfo=None)).total_seconds())
        )

    @staticmethod
    def is_client_user_type_compatible(client_user_type: int | None, user_type: int) -> bool:
        """校验客户端绑定类型是否允许服务指定主体类型。"""
        if type(user_type) is not int:
            return False
        if user_type == UserTypeEnum.ADMIN.code:
            return client_user_type in (None, UserTypeEnum.ADMIN.code)
        if user_type == UserTypeEnum.MEMBER.code:
            return client_user_type == UserTypeEnum.MEMBER.code
        if user_type == UserTypeEnum.CLIENT.code:
            return client_user_type == UserTypeEnum.CLIENT.code
        return False

    @staticmethod
    def calculate_ttl(expiry: datetime) -> int:
        return OAuth2Utils.get_expires_in(expiry)

    @staticmethod
    def convert_expiry_to_timestamp(expiry: datetime) -> int:
        return int(expiry.replace(tzinfo=timezone.utc).timestamp() * 1000)

    @staticmethod
    def build_token_payload(token_record) -> dict:
        return {
            "user_id": token_record.user_id,
            "user_type": token_record.user_type,
            "scopes": token_record.scopes,
            "client_id": token_record.client_id,
            "exp": int(token_record.expires_time.replace(tzinfo=timezone.utc).timestamp()),
        }

    @staticmethod
    def generate_token() -> str:
        return OpaqueToken.generate()

    @staticmethod
    def get_expiry(client, token_type: str) -> datetime:
        seconds = {
            "access": client.access_token_validity_seconds,
            "refresh": client.refresh_token_validity_seconds,
        }[token_type]
        return datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=seconds)

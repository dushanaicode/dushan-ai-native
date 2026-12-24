from __future__ import annotations

import base64
import hashlib
import hmac
import re
from typing import Protocol, runtime_checkable

from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants

PKCE_METHOD_S256 = "S256"
_PKCE_S256_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_PKCE_VERIFIER_RE = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")


def validate_pkce_challenge(
    code_challenge: str | None, code_challenge_method: str | None
) -> tuple[str | None, str | None]:
    """校验授权端点的 PKCE 参数：仅支持 S256，不带挑战时两项同为空。"""
    if code_challenge is None and code_challenge_method is None:
        return None, None
    if code_challenge_method is not None and code_challenge_method != PKCE_METHOD_S256:
        raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_PKCE_METHOD_UNSUPPORTED)
    if code_challenge_method is None:
        # RFC 7636 §4.3 省略方法默认等价 plain，本系统仅支持 S256
        raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_PKCE_METHOD_UNSUPPORTED)
    if code_challenge is None:
        raise ServiceException(
            GlobalErrorCodeConstants.BAD_REQUEST,
            msg="invalid_request: 指定 code_challenge_method 时必须提供 code_challenge",
            message_key="system.oauth2_grant.challenge_required",
        )
    if _PKCE_S256_CHALLENGE_RE.fullmatch(code_challenge) is None:
        raise ServiceException(
            GlobalErrorCodeConstants.BAD_REQUEST,
            msg="invalid_request: code_challenge 必须为合法的 43 位 S256 Base64URL 摘要",
            message_key="system.oauth2_grant.challenge_invalid",
        )
    return code_challenge, PKCE_METHOD_S256


def verify_pkce_verifier(
    code_challenge: str | None,
    code_challenge_method: str | None,
    code_verifier: str | None,
) -> None:
    """在令牌端点按已持久化挑战校验 code_verifier，并对无挑战授权码实施防降级检查。"""
    if code_challenge is None and code_challenge_method is None:
        if code_verifier is not None:
            raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_PKCE_VERIFIER_UNEXPECTED)
        return
    if code_challenge_method != PKCE_METHOD_S256:
        raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_PKCE_METHOD_UNSUPPORTED)
    if code_challenge is None:
        raise ValueError("授权码 PKCE 持久化记录缺失 code_challenge")
    if code_verifier is None or not code_verifier.strip():
        raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_PKCE_VERIFIER_MISSING)
    if _PKCE_VERIFIER_RE.fullmatch(code_verifier) is None:
        raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_PKCE_VERIFIER_MISMATCH)
    computed = (
        base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    if not hmac.compare_digest(computed, code_challenge):
        raise ServiceException(ErrorCodeConstants.OAUTH2_GRANT_PKCE_VERIFIER_MISMATCH)


@runtime_checkable
class OAuth2CodeService(Protocol):
    async def create_authorization_code(
        self,
        user_id,
        user_type,
        client_id,
        scopes,
        redirect_uri,
        state,
        *,
        code_challenge: str | None = None,
        code_challenge_method: str | None = None,
    ) -> str: ...

    async def consume_authorization_code(
        self,
        code,
        *,
        client_id,
        redirect_uri,
        state,
        code_verifier: str | None = None,
    ): ...

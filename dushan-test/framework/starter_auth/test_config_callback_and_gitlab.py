from types import SimpleNamespace

import pytest

from framework.starter_auth.core.auth_url_policy import AuthUrlPolicy
from framework.starter_auth.definitions.constants.auth_error_codes import AuthErrorCodes as Codes
from framework.starter_auth.exception.auth_exception import AuthException
from framework.starter_auth.model.auth_callback import AuthCallback
from framework.starter_auth.provider.gitlab_provider import GitlabProvider

pytestmark = pytest.mark.unit

VALID_STATE = "a" * 64


@pytest.mark.parametrize(
    "pairs",
    [
        [("code", "abc")],
        [("state", ""), ("code", "abc")],
        [("state", "not-64-hex"), ("code", "abc")],
        [("state", "g" * 64), ("code", "abc")],
        [("error", "access_denied")],
    ],
)
def test_auth_callback_parse_rejects_missing_or_malformed_state_immediately(pairs):
    with pytest.raises(AuthException) as caught:
        AuthCallback.parse(pairs, code_parameter="code", client_id="client-a")
    assert caught.value.error_code == Codes.STATE


@pytest.mark.parametrize(
    "pairs",
    [
        [("state", VALID_STATE)],
        [("state", VALID_STATE), ("code", "")],
        [("state", VALID_STATE), ("error", "access_denied"), ("code", "abc")],
        [("state", VALID_STATE), ("error", "access_denied"), ("code", "")],
    ],
)
def test_auth_callback_parse_distinguishes_missing_empty_and_denied_code(pairs):
    with pytest.raises(AuthException) as caught:
        AuthCallback.parse(pairs, code_parameter="code", client_id="client-a")
    assert caught.value.error_code == Codes.INPUT


def test_auth_callback_parse_accepts_valid_success_and_denied_callbacks():
    ok = AuthCallback.parse(
        [("state", VALID_STATE), ("code", "auth-code")],
        code_parameter="code",
        client_id="client-a",
    )
    assert ok == AuthCallback(state=VALID_STATE, code="auth-code", denied=False)

    denied = AuthCallback.parse(
        [("state", VALID_STATE), ("error", "access_denied")],
        code_parameter="code",
        client_id="client-a",
    )
    assert denied == AuthCallback(state=VALID_STATE, code="", denied=True)


def test_gitlab_validate_client_does_not_mask_unexpected_errors(monkeypatch):
    def explode(*args, **kwargs):
        raise RuntimeError("unexpected policy bug")

    monkeypatch.setattr(AuthUrlPolicy, "require", explode)
    config = SimpleNamespace(
        source="GITLAB",
        options={"base_url": "https://gitlab.example.com"},
        redirect_uri="https://app.example.com/cb",
        scopes=("read_user",),
    )
    settings = SimpleNamespace(allow_loopback_http=False)
    monkeypatch.setattr(
        GitlabProvider.__mro__[1], "validate_client", classmethod(lambda cls, c, s: None)
    )
    with pytest.raises(RuntimeError, match="unexpected policy bug"):
        GitlabProvider.validate_client(config, settings)

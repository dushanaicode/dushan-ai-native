import base64
import secrets

import pytest
from pydantic import SecretStr, ValidationError

from framework.common.exception import ServiceException
from framework.starter_ai.public import AiSettings
from module_ai.controller.admin.provider.vo.provider_create_req_vo import ProviderCreateReqVO
from module_ai.controller.admin.provider.vo.provider_rotate_req_vo import ProviderRotateReqVO
from module_ai.dal.dataobject.provider.ai_provider_do import AiProviderDO
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.util.provider.credential_utils import CredentialUtils


def settings():
    return AiSettings(
        enabled=True,
        private_origins=[],
        active_kid="current",
        master_keys={
            k: SecretStr(base64.b64encode(secrets.token_bytes(32)).decode())
            for k in ("current", "other")
        },
    )


@pytest.mark.parametrize(
    "change",
    [
        {"id": 12},
        {"base_url": "https://other.example/api"},
        {"protocol": "another"},
        {"key_kid": "other"},
        {"key_kid": "missing"},
        {"key_cipher": "invalid!"},
        {"key_cipher": "AA=="},
    ],
)
def test_credentials_bound_to_record_and_destination(change):
    cfg = settings()
    clear = SecretStr(secrets.token_urlsafe(30))
    args = (cfg, 11, "chat_completions", "https://model.example/v1", clear)
    kid, ciphertext = CredentialUtils.encrypt(*args)
    assert ciphertext != CredentialUtils.encrypt(*args)[1]
    row = AiProviderDO(
        id=11, protocol=args[2], base_url=args[3], key_kid=kid, key_cipher=ciphertext
    )
    assert CredentialUtils.decrypt(cfg, row) == clear
    for name, value in change.items():
        setattr(row, name, value)
    with pytest.raises(ServiceException) as exc:
        CredentialUtils.decrypt(cfg, row)
    assert exc.value.error_code == Errors.CREDENTIAL_UNAVAILABLE
    assert clear.get_secret_value() not in str(exc.value)


@pytest.mark.parametrize(
    ("model", "fields"),
    [
        (ProviderCreateReqVO, dict(code="demo", name="Example", protocol="chat_completions")),
        (ProviderRotateReqVO, dict(id="11", version=1)),
    ],
)
def test_api_key_is_write_only(model, fields):
    clear = secrets.token_urlsafe(37)
    body = dict(**fields, baseUrl="https://model.example/v1", apiKey=clear)
    req = model.model_validate(body)
    assert clear not in repr(req)
    assert "apiKey" not in req.model_dump(mode="json", by_alias=True)
    with pytest.raises(ValidationError) as caught:
        model.model_validate(body | {"apiKey": clear * 100})
    assert clear not in str(caught.value)
    for invalid in (
        " " + clear,
        clear + " ",
        clear + "\n",
        clear + "\x7f",
        "密" + clear,
        "a\tb",
        "",
    ):
        with pytest.raises(ValidationError) as caught:
            model.model_validate(body | {"apiKey": invalid})
        assert clear not in str(caught.value)
    printable = "a b~!"
    assert (
        model.model_validate(body | {"apiKey": printable}).api_key.get_secret_value() == printable
    )
    del body["apiKey"]
    with pytest.raises(ValidationError):
        model.model_validate(body)

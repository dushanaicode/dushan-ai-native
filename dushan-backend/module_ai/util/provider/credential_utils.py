import base64
import json
import secrets
from typing import Annotated

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import AfterValidator, Field, SecretStr

from framework.common.exception import ServiceException
from framework.starter_ai.public import AiSettings
from module_ai.dal.dataobject.provider.ai_provider_do import AiProviderDO
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors


def _validate_api_key(value: SecretStr) -> SecretStr:
    key = value.get_secret_value()
    if not key.isascii() or not key.isprintable() or key.strip() != key:
        raise ValueError("API Key 必须为可打印的 ASCII 字符，首尾不能有空白")
    return value


ProviderApiKey = Annotated[
    SecretStr,
    Field(min_length=1, max_length=2048, repr=False, exclude=True),
    AfterValidator(_validate_api_key),
]


class CredentialUtils:
    """只接受启动时已校验的密钥环。地址或记录发生变化必须重新录入凭据。"""

    @staticmethod
    def _aad(identifier: int, kid: str, protocol: str, base_url: str) -> bytes:
        return json.dumps(
            ["ai.provider", identifier, kid, protocol, base_url],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()

    @staticmethod
    def _cipher(settings: AiSettings, kid: str) -> AESGCM:
        keys = settings.master_keys
        if keys is None or kid not in keys:
            raise ServiceException(Errors.CREDENTIAL_UNAVAILABLE)
        return AESGCM(base64.b64decode(keys[kid].get_secret_value(), validate=True))

    @classmethod
    def encrypt(
        cls, settings: AiSettings, identifier: int, protocol: str, base_url: str, api_key: SecretStr
    ) -> tuple[str, str]:
        kid = settings.active_kid
        if kid is None:
            raise ServiceException(Errors.CREDENTIAL_UNAVAILABLE)
        nonce = secrets.token_bytes(12)
        aad = cls._aad(identifier, kid, protocol, base_url)
        sealed = cls._cipher(settings, kid).encrypt(nonce, api_key.get_secret_value().encode(), aad)
        return kid, base64.b64encode(nonce + sealed).decode("ascii")

    @classmethod
    def decrypt(cls, settings: AiSettings, row: AiProviderDO) -> SecretStr:
        aad = cls._aad(row.id, row.key_kid, row.protocol, row.base_url)
        cipher = cls._cipher(settings, row.key_kid)
        try:
            data = base64.b64decode(row.key_cipher, validate=True)
            return SecretStr(cipher.decrypt(data[:12], data[12:], aad).decode())
        except (InvalidTag, ValueError):
            raise ServiceException(Errors.CREDENTIAL_UNAVAILABLE) from None

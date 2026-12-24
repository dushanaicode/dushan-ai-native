from typing import Annotated, Literal

from pydantic import ConfigDict, Field, SecretStr

from framework.starter_config.public import ConfigModel

CredentialRef = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")]
Identity = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Material = Annotated[SecretStr, Field(min_length=1, repr=False, exclude=True)]
Mode = Literal["dev", "test", "staging", "prod"]


class CredentialSettings(ConfigModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    mode: Mode
    credential_ref: CredentialRef
    merchant_no: Identity
    gateway_app_id: Identity

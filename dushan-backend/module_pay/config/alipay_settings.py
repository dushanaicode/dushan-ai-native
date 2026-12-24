from typing import Literal

from pydantic import StrictBool

from module_pay.config.credential_settings import CredentialSettings, Material


class AlipaySettings(CredentialSettings):
    product: Literal["ALI_PC"]
    sandbox: StrictBool
    private_key: Material
    platform_public_key: Material

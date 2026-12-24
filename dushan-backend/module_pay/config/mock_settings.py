from typing import Literal

from module_pay.config.credential_settings import CredentialSettings


class MockSettings(CredentialSettings):
    product: Literal["MOCK"]
    mode: Literal["dev", "test"]
    merchant_no: Literal["MOCK"]
    gateway_app_id: Literal["MOCK"]

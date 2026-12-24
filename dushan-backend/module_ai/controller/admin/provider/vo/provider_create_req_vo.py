from pydantic import ConfigDict, Field

from framework.common.schemas import BaseRequestVO
from module_ai.util.provider.credential_utils import ProviderApiKey


class ProviderCreateReqVO(BaseRequestVO):
    model_config = ConfigDict(hide_input_in_errors=True)

    code: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    name: str = Field(min_length=1, max_length=64)
    protocol: str = Field(min_length=1, max_length=64)
    base_url: str = Field(min_length=1, max_length=255)
    api_key: ProviderApiKey

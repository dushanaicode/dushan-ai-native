from pydantic import ConfigDict, Field

from framework.common.schemas.request import IdReqVO
from module_ai.util.provider.credential_utils import ProviderApiKey


class ProviderRotateReqVO(IdReqVO):
    model_config = ConfigDict(hide_input_in_errors=True)

    version: int = Field(strict=True, ge=1, le=2147483647)
    base_url: str = Field(min_length=1, max_length=255)
    api_key: ProviderApiKey

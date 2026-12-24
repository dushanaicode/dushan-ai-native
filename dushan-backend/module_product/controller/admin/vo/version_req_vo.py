from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO


class VersionReqVO(BaseRequestVO):
    id: SnowflakeIdInput
    version: Annotated[int, Field(strict=True, ge=1, le=2147483647)]

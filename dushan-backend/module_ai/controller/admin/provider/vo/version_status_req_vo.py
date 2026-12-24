from pydantic import Field

from framework.common.schemas.request import UpdateStatusReqVO


class VersionStatusReqVO(UpdateStatusReqVO):
    version: int = Field(strict=True, ge=1, le=2147483647)
